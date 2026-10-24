"""Guest isolation, catalogue/search/tickets on the existing transactional tables.

Relations live as versioned records in meta, included in the same PostgreSQL CAS
aggregate as bags/photos/actions. No second database or process-local persistence.
"""
import hashlib
import hmac
import json
import os
import secrets
import time


def error(message, status=400):
    from .store import DomainError
    return DomainError(message, status)


class ProductMixin:
    def issue_identity(self, role, owner, lifetime):
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.db() as db:
            db.execute('DELETE FROM sessions WHERE expires<?', (time.time(),))
            db.execute('INSERT INTO sessions VALUES(?,?,?,?)', (digest, role, owner, time.time()+lifetime))
            if role == 'staff':
                self.set_meta(db, 'admin-auth:'+digest, self.admin_version())
        return token

    @staticmethod
    def admin_version():
        secret = os.environ.get('BAGVISION_ADMIN_PASSWORD', '')
        return hashlib.sha256(secret.encode()).hexdigest() if len(secret) >= 12 else None

    def identity(self, token, admin=False):
        from .store import Store
        if not isinstance(token, str) or not 32 <= len(token) <= 128:
            raise error('Откройте пользовательский режим заново.' if not admin else 'Требуется вход администратора.', 401)
        digest = hashlib.sha256(token.encode()).hexdigest()
        session = Store.session(self, digest)
        expected = 'admin:' if admin else 'guest:'
        if not session['owner'].startswith(expected) or session['role'] != ('staff' if admin else 'passenger'):
            raise error('Недостаточно прав.', 403)
        if admin:
            with self.db() as db:
                version = self.get_meta(db, 'admin-auth:'+digest)
            if not self.admin_version() or not hmac.compare_digest(str(version), self.admin_version()):
                raise error('Вход администратора отключён или устарел.', 401)
        return session

    def product_execute(self, operation, token=None, payload=None):
        payload = payload or {}
        if operation == 'product_pilot_create':
            return self.pilot_create(payload)
        if operation == 'product_guest':
            try:
                self.identity(token)
                return {'cookie': None, 'guest': True}
            except Exception as exc:
                from .store import DomainError
                if not isinstance(exc, DomainError): raise
            return {'cookie': self.issue_identity('passenger', 'guest:'+secrets.token_hex(20), 365*86400), 'guest': True}
        if operation == 'product_admin_login':
            guest = self.identity(token)
            if not self.admin_version():
                raise error('Административный вход не настроен. Задайте серверный BAGVISION_ADMIN_PASSWORD (не менее 12 символов).', 503)
            password = payload.get('password')
            valid = isinstance(password, str) and len(password) <= 512 and hmac.compare_digest(hashlib.sha256(password.encode()).hexdigest(), self.admin_version())
            with self.db() as db:
                now = time.time()
                keys = ['admin-limit:'+guest['owner'], 'admin-limit:global']
                records = [self.get_meta(db, key) or {'start':now,'count':0} for key in keys]
                records = [r if now-r['start'] < 60 else {'start':now,'count':0} for r in records]
                if records[0]['count'] >= 5 or records[1]['count'] >= 30:
                    return {'denied':429}
                if not valid:
                    for key, record in zip(keys, records):
                        record['count'] += 1; self.set_meta(db, key, record)
                    return {'denied':401}
            return {'cookie': self.issue_identity('staff','admin:'+secrets.token_hex(12),8*3600), 'admin':True}
        admin = operation.startswith('product_admin_')
        session = self.identity(token, admin=admin)
        if operation == 'product_admin_pilots':
            with self.db() as db:
                return {'requests': sorted(self.records(db, 'pilot-request:'), key=lambda r:r['created'], reverse=True)}
        if operation == 'product_admin_logout':
            with self.db() as db: db.execute('DELETE FROM sessions WHERE token=?',(session['token'],))
            return {'ok':True}
        methods = {
            'product_user_state': self.user_state, 'product_admin_state': self.admin_state,
            'product_user_save': self.personal_save, 'product_user_search': self.personal_search,
            'product_user_delete': self.personal_delete, 'product_admin_correct': self.correct_observation,
            'product_user_select': self.personal_select, 'product_user_ticket': self.ticket_create,
            'product_admin_ticket': self.ticket_action, 'product_admin_catalog': self.catalog_save,
            'product_admin_observe': self.observe, 'product_admin_action': self.perform,
            'product_admin_settings': self.settings, 'product_admin_plan': self.catalog_plan,
            'product_admin_import': self.catalog_import,
        }
        if operation in ('product_user_photo','product_admin_photo'):
            return self.product_photo(payload['id'],session)
        if operation in ('product_user_get','product_admin_get'):
            return self.product_get(payload,session)
        method = methods.get(operation)
        if method is None: raise error('Метод не найден.',404)
        return method(payload,session)

    def pilot_create(self, payload):
        """Public contact request, atomically persisted in the existing CAS aggregate."""
        import uuid
        import re
        event = payload.get('event_id')
        try:
            if not isinstance(event,str) or str(uuid.UUID(event)) != event:
                raise ValueError()
        except (ValueError, AttributeError):
            raise error('Обновите страницу и повторите отправку заявки.') from None
        fields = {}
        for key,label,minimum,maximum in [('name','Имя',2,80),('contact','Контакт',5,160),
                                         ('organization','Организация',0,160),('comment','Комментарий',0,1000)]:
            value = payload.get(key,'')
            if not isinstance(value,str): raise error(label+': ожидается текст.')
            value = value.strip()
            if not minimum <= len(value) <= maximum or any(ord(c)<32 and c not in '\n\t' for c in value):
                raise error(f'{label}: от {minimum} до {maximum} символов.')
            fields[key] = value
        contact=fields['contact']
        email=bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',contact))
        phone=bool(re.fullmatch(r'[+\d() .-]+',contact)) and 7<=sum(c.isdigit() for c in contact)<=15
        messenger=bool(re.fullmatch(r'@[A-Za-z0-9_]{5,32}',contact))
        if not (email or phone or messenger):
            raise error('Укажите email, телефон (7–15 цифр) или контакт @username.')
        digest=self.fingerprint(fields)
        with self.db() as db:
            previous=self.get_meta(db,'pilot-event:'+event)
            if previous:
                if previous['fingerprint']!=digest:raise error('Эта отправка уже сохранена с другим содержимым. Обновите страницу для новой заявки.',409)
                return {'saved':True,'request_id':previous['id']}
            now=time.time()
            limit=self.get_meta(db,'pilot-limit') or {'start':now,'count':0}
            if now-limit['start']>=3600:limit={'start':now,'count':0}
            if limit['count']>=100:raise error('Слишком много заявок. Повторите отправку позже.',429)
            identity=self.uid('pilot_')
            self.set_meta(db,'pilot-request:'+identity,{'id':identity,'created':now,**fields})
            self.set_meta(db,'pilot-event:'+event,{'id':identity,'fingerprint':digest})
            limit['count']+=1;self.set_meta(db,'pilot-limit',limit)
            return {'saved':True,'request_id':identity}

    def records(self, db, prefix):
        return [json.loads(r[0]) for r in db.execute('SELECT value FROM meta WHERE key LIKE ? ORDER BY key',(prefix+'%',))]

    def record(self, db, prefix, identity, session):
        result = self.get_meta(db, prefix+str(identity))
        if not result or (session['role'] != 'staff' and (result['owner'] != session['owner'] or self.get_meta(db,'personal-deleted:'+str(result.get('bag_id'))))):
            raise error('Запись не найдена.',404)
        return result

    def own_bag(self, db, identity, session):
        bag = db.execute('SELECT * FROM bags WHERE id=? AND owner=?',(identity,session['owner'])).fetchone()
        if not bag or self.get_meta(db,'personal-deleted:'+str(identity)): raise error('Личная сумка не найдена.',404)
        return bag

    @staticmethod
    def is_catalog(bag):
        return not bag['demo'] and not bag['owner'].startswith('guest:')

    def catalog_bag(self, db, identity):
        bag = db.execute('SELECT * FROM bags WHERE id=?',(identity,)).fetchone()
        if not bag or not self.is_catalog(bag): raise error('Объект каталога не найден.',404)
        return bag

    def photo_ids(self, db, bag_id):
        return [r[0] for r in db.execute('SELECT id FROM photos WHERE bag_id=? ORDER BY rowid',(bag_id,))]

    def repeated(self, db, payload, session):
        key = self.event_key(payload); digest = self.fingerprint(payload)
        previous = db.execute('SELECT * FROM actions WHERE event_key=?',(key,)).fetchone()
        if previous and (previous['actor'] != session['owner'] or previous['fingerprint'] != digest):
            raise error('Событие уже использовано.',409)
        return previous, key, digest

    def decode_images(self, images, reference=False):
        if not isinstance(images,list) or not 1 <= len(images) <= 4: raise error('Добавьте от одной до четырёх фотографий.')
        try:
            result = [self.engine.decode(image) for image in images]
            if reference:
                for _,features in result: self.engine.validate_reference(features)
            return result
        except ValueError as exc: raise error(str(exc)) from None

    def personal_link(self, db, bag_id):
        if self.get_meta(db,'personal-deleted:'+bag_id):return None
        link=self.get_meta(db,'personal-link:'+bag_id)
        if link:return link
        # Compatible read of old selections; no name/order-based association.
        selected=[q for q in self.records(db,'query:') if q['bag_id']==bag_id and q.get('selected')]
        if not selected:return None
        q=max(selected,key=lambda q:q.get('confirmed_at',q['created']))
        return {'catalog_id':q['selected'],'query_id':q['id'],'confirmed_at':q.get('confirmed_at',q['created'])}

    def personal_save(self, payload, session):
        with self.db() as db:
            existing=self.own_bag(db,payload['bag_id'],session) if payload.get('bag_id') else None
            previous,key,digest=self.repeated(db,payload,session)
            if previous:
                self.own_bag(db,previous['bag_id'],session)
                return {'bag_id':previous['bag_id']}
            name=existing['name'] if existing else str(payload.get('name') or 'Моя сумка').strip()
            if not 2<=len(name)<=80:raise error('Название: 2–80 символов.')
            count=len(self.photo_ids(db,existing['id'])) if existing else 0
            images=payload.get('images')
            if isinstance(images,list) and count+len(images)>4:raise error('Для одной сумки можно сохранить не больше четырёх ракурсов.')
            decoded=self.decode_images(images)
            bag_id=existing['id'] if existing else self.uid('personal_')
            if not existing:db.execute('INSERT INTO bags VALUES(?,?,?,?,?,?,0)',(bag_id,session['owner'],name,'',0,time.time()))
            for data,features in decoded:self.add_photo(db,bag_id,data,features,False)
            self.action(db,session,'personal_views_added' if existing else 'personal_saved',bag_id,None,None,
                        'Добавлен ракурс личной сумки. Привязка и маршрут сохранены.' if existing else 'Личная фотография сохранена. В общий индекс не добавлена.',False,key,digest)
            return {'bag_id':bag_id}

    def personal_delete(self,payload,session):
        with self.db() as db:
            bag=db.execute('SELECT * FROM bags WHERE id=? AND owner=?',(payload.get('bag_id'),session['owner'])).fetchone()
            if not bag:raise error('Личная сумка не найдена.',404)
            previous,key,digest=self.repeated(db,payload,session)
            if previous or self.get_meta(db,'personal-deleted:'+bag['id']):return {'ok':True,'bag_id':bag['id']}
            self.set_meta(db,'personal-deleted:'+bag['id'],{'owner':session['owner'],'at':time.time(),'event_id':key})
            db.execute('DELETE FROM meta WHERE key=?',('personal-link:'+bag['id'],))
            for ticket in self.records(db,'ticket:'):
                if ticket['bag_id']==bag['id'] and ticket['state']!='closed':
                    ticket.update(state='closed',closed=time.time(),resolution='Личная карточка убрана пользователем.')
                    ticket['events'].append({'kind':'personal_removed','ts':time.time()});self.set_meta(db,'ticket:'+ticket['id'],ticket)
            self.action(db,session,'personal_removed',bag['id'],None,None,'Карточка убрана из личного списка. Каталог и исходные фотографии сохранены.',False,key,digest)
            return {'ok':True,'bag_id':bag['id']}

    def correct_observation(self,payload,session):
        self.staff(session)
        with self.db() as db:
            previous,key,digest=self.repeated(db,payload,session)
            if previous:return self.get_meta(db,'event-correction:'+key)
            old=db.execute('SELECT * FROM observations WHERE id=?',(payload.get('observation_id'),)).fetchone()
            if not old or old['demo'] or old['result']!='confirmed':raise error('Нужно действующее подтверждённое наблюдение.',409)
            note=str(payload.get('note') or '').strip()
            if not 3<=len(note)<=500:raise error('Кратко объясните исправление: 3–500 символов.')
            target=None
            if payload.get('catalog_id'):
                target=self.catalog_bag(db,payload['catalog_id'])
                if not target['flight']:raise error('Сначала назначьте рейс выбранному багажу.')
                if payload.get('zone') not in {r[0] for r in db.execute('SELECT id FROM zones')}:raise error('Выберите контрольную зону.')
            before={k:old[k] for k in ('id','bag_id','zone','ts','photo_id','result')}
            db.execute("UPDATE observations SET result='retracted' WHERE id=?",(old['id'],))
            db.execute("UPDATE alerts SET state='closed',closed=? WHERE observation_id=? AND kind='identity'",(time.time(),old['id']))
            replacement=None
            if target:
                replacement=self.uid('ob_')
                # Same physical event/photo/time; a correction is not a new sighting.
                db.execute('INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?,?,?)',(replacement,key,digest,old['ts'],payload['zone'],old['source'],old['photo_id'],target['id'],'confirmed',old['candidates'],0))
            record={'before':before,'replacement_id':replacement,'note':note,'at':time.time(),'actor':session['owner']}
            self.set_meta(db,'observation-correction:'+old['id'],record)
            for bag_id in {old['bag_id'],target['id'] if target else old['bag_id']}:self.reconcile_route(db,bag_id)
            self.action(db,session,'observation_corrected',old['bag_id'],None,old['id'],'Исправлено наблюдение: '+note,False,key,digest)
            if target and target['id']!=old['bag_id']:self.action(db,session,'observation_reassigned',target['id'],None,replacement,'Наблюдение перенесено после ручной проверки: '+note,False)
            result={'ok':True,'observation_id':old['id'],'replacement_id':replacement}
            self.set_meta(db,'event-correction:'+key,result)
            return result

    def reconcile_route(self,db,bag_id):
        bag=self.catalog_bag(db,bag_id)
        if not bag['flight']:return
        flight=self.flight(bag);expected=['checkin','sort',flight['zone'],flight['aircraft']]
        rows=db.execute("SELECT * FROM observations WHERE bag_id=? AND result='confirmed' AND demo=0 ORDER BY ts,rowid",(bag_id,)).fetchall()
        live={row['id']:row for row in rows}
        restores=db.execute("SELECT a.observation_id FROM actions a JOIN alerts l ON l.id=a.alert_id WHERE a.bag_id=? AND a.kind='restore' AND l.kind='route'",(bag_id,)).fetchall()
        cutoff=max((live[r[0]]['ts'] for r in restores if r[0] in live and live[r[0]]['zone'] in (flight['zone'],flight['aircraft'])),default=float('-inf'))
        wrong=[r for r in rows if r['zone'] not in expected and r['ts']>cutoff]
        active=db.execute("SELECT * FROM alerts WHERE bag_id=? AND kind='route' AND state!='closed'",(bag_id,)).fetchone()
        if wrong:
            first,last=wrong[0],wrong[-1]
            zones={r['id']:r['name'] for r in db.execute('SELECT id,name FROM zones')}
            reason='Назначена '+zones[flight['zone']]+'. Багаж обнаружен: '+zones[last['zone']]+'.'
            identity=active['id'] if active else self.alert(db,bag_id,last['id'],'route',reason,False)
            db.execute('UPDATE alerts SET observation_id=?,reason=?,created=?,restored=NULL WHERE id=?',(last['id'],reason,first['ts'],identity))
        elif active:
            db.execute("UPDATE alerts SET state='closed',closed=? WHERE id=?",(time.time(),active['id']))
        latest=rows[-1] if rows else None
        missing=[]
        if latest and latest['zone'] in expected:
            seen={r['zone'] for r in rows}
            missing=[z for z in expected[:expected.index(latest['zone'])] if z not in seen]
        old_missing=db.execute("SELECT * FROM alerts WHERE bag_id=? AND kind='missing' AND state!='closed'",(bag_id,)).fetchone()
        if missing:
            names={r['id']:r['short'] for r in db.execute('SELECT id,short FROM zones')}
            reason='Нет подтверждения этапов: '+', '.join(names[z] for z in missing)+'. Последнее наблюдение сохранено; требуется проверка истории.'
            reviewed=db.execute("SELECT 1 FROM alerts WHERE bag_id=? AND kind='missing' AND state='closed' AND observation_id=? AND reason=?",(bag_id,latest['id'],reason)).fetchone()
            if not reviewed:
                identity=old_missing['id'] if old_missing else self.alert(db,bag_id,latest['id'],'missing',reason,False)
                db.execute('UPDATE alerts SET reason=?,observation_id=? WHERE id=?',(reason,latest['id'],identity))
        elif old_missing:db.execute("UPDATE alerts SET state='closed',closed=? WHERE id=?",(time.time(),old_missing['id']))
        for alert in db.execute("SELECT id,observation_id FROM alerts WHERE bag_id=? AND kind='delay' AND state!='closed'",(bag_id,)):
            if alert['observation_id'] not in live:db.execute("UPDATE alerts SET state='closed',closed=? WHERE id=?",(time.time(),alert['id']))

    def references(self, db):
        rows = db.execute('SELECT p.id,p.bag_id,p.features,b.owner,b.demo FROM photos p JOIN bags b ON p.bag_id=b.id WHERE p.demo=0')
        result=[]
        for row in rows:
            if not self.is_catalog(row): continue
            info = self.get_meta(db,'catalog:'+row['bag_id']) or {}
            if info.get('status') != 'ready': continue  # Unowned legacy rows stay admin-only until explicit cataloguing.
            if 'reference_audit' in info and row['id'] not in info['reference_audit']['accepted_photo_ids']: continue
            features=json.loads(row['features'])
            if not self.engine.compatible(features):
                raise error('Признаки каталога несовместимы с моделью. Требуется явное переиндексирование.',503)
            if self.engine.neural and (not features.get('object_found') or features.get('multiple_objects')):continue
            result.append((row['bag_id'],features))
        return result

    def personal_search(self, payload, session):
        with self.db() as db:
            bag=self.own_bag(db,payload.get('bag_id'),session)
            previous,key,digest=self.repeated(db,payload,session)
            if previous:return {'query_id':self.get_meta(db,'event-query:'+key)}
            if not self.engine.neural: raise error('Для поиска требуется нейросетевая версия. Базовый алгоритм не включался.',503)
            photo=db.execute('SELECT * FROM photos WHERE bag_id=? AND (? IS NULL OR id=?) ORDER BY rowid LIMIT 1',
                             (bag['id'],payload.get('photo_id'),payload.get('photo_id'))).fetchone()
            if not photo:raise error('Снимок этой сумки не найден.',404)
            feature_started=time.monotonic()
            features=json.loads(photo['features'])
            prior = self.record(db,'query:',payload['query_id'],session) if payload.get('query_id') else None
            if prior and (prior['bag_id']!=bag['id'] or prior.get('selected')):
                raise error('Нельзя изменить этот поисковый запрос.',409)
            region=payload.get('region')
            if region is not None:
                try: features={**self.engine.extract_region(self.catalog_photo_bytes(photo),region),'image':features.get('image',{})}
                except ValueError as exc: raise error(str(exc)) from None
            elif features.get('multiple_objects') and not features.get('regions'):
                # Older photos retain their original pixels and stored embedding.
                import base64
                source_image=features.get('image',{})
                _,features=self.engine.decode({'type':'image/jpeg','data':base64.b64encode(self.catalog_photo_bytes(photo)).decode()})
                features['image']=source_image
            feature_ms=round((time.monotonic()-feature_started)*1000,2) if region is not None else 0
            settings=self.get_meta(db,'settings');started=time.monotonic()
            references=self.references(db)
            result,ranked=self.engine.retrieve(features,references,settings['threshold'],settings['margin'])
            reason='empty_index' if not references else 'object_not_found' if not features.get('object_found') and not features.get('manual_region') else 'multiple_objects' if features.get('multiple_objects') else 'low_similarity' if ranked and ranked[0]['score']<settings['threshold'] else None
            # Display nearest neighbours for manual inspection, independently of
            # the engine's decision thresholds and detector confidence.
            selection_required=bool(references and features.get('multiple_objects') and region is None)
            candidates=[] if selection_required else self.offered_candidates({'candidates':ranked})
            vector=features.get('embedding',[])
            query={'id':prior['id'] if prior else self.uid('query_'),'owner':session['owner'],'bag_id':bag['id'],'created':time.time(),
                   'result':result,'feature_ms':feature_ms,'selection_required':selection_required,'regions':features.get('regions',[]),'candidates':candidates,'selected':None,'processing_ms':round((time.monotonic()-started)*1000,2),
                   'signature':self.engine.signature,'threshold':settings['threshold'],'margin':settings['margin'],'reason':reason,
                   'index':{'objects':len({identity for identity,_ in references}),'views':len(references)},
                   'source':{'photo_id':photo['id'],'region':region,**features.get('image',{}),
                             'feature_sha256':hashlib.sha256(json.dumps(vector).encode()).hexdigest(),'dimension':len(vector),
                             'norm':sum(v*v for v in vector)**.5,
                             **{k:features.get(k) for k in ('object_found','multiple_objects','rotation','crop_box','crop_method')}}}
            if prior:
                query['revisions']=prior.get('revisions',[])+[{k:prior.get(k) for k in ('created','source','candidates','result','index')}]
            self.set_meta(db,'query:'+query['id'],query);self.set_meta(db,'event-query:'+key,query['id'])
            self.action(db,session,'searched',bag['id'],None,None,'Выполнен нейросетевой поиск. Совпадение не подтверждено.',False,key,digest)
            return {'query_id':query['id']}

    def personal_select(self,payload,session):
        with self.db() as db:
            query=self.record(db,'query:',payload.get('query_id'),session)
            previous,key,digest=self.repeated(db,payload,session)
            if previous:return {'ok':True,'query_id':query['id']}
            candidate=payload.get('catalog_id')
            pending_region=self.query_view(db,query).get('selection_required',False)
            offered=set() if pending_region else {c['bag_id'] for c in self.offered_candidates(query)}
            for ticket in self.records(db,'ticket:'):
                if ticket['owner']==session['owner'] and ticket['query_id']==query['id'] and ticket.get('proposal'):
                    offered.add(ticket['proposal'])
            if candidate not in offered:raise error('Этот вариант не предлагался для вашего запроса.',404)
            self.catalog_bag(db,candidate)
            if query.get('selected') and query['selected'] != candidate:raise error('Совпадение уже подтверждено.',409)
            link=self.personal_link(db,query['bag_id'])
            if link and link['catalog_id']!=candidate:raise error('Эта личная карточка уже привязана к другой сумке. Существующая привязка сохранена.',409)
            self.set_meta(db,'personal-link:'+query['bag_id'],link or {'catalog_id':candidate,'query_id':query['id'],'confirmed_at':time.time()})
            query['selected']=candidate;query['confirmed_at']=time.time();self.set_meta(db,'query:'+query['id'],query)
            self.action(db,session,'selected',query['bag_id'],None,None,'Пользователь явно выбрал соответствие. Маршрут взят из подтверждённых наблюдений каталога.',False,key,digest)
            for ticket in self.records(db,'ticket:'):
                if ticket['owner']==session['owner'] and ticket['bag_id']==query['bag_id'] and ticket['state']!='closed':
                    ticket['state']='closed';ticket['closed']=time.time();ticket['events'].append({'kind':'user_confirmed','ts':time.time()});self.set_meta(db,'ticket:'+ticket['id'],ticket)
            return {'ok':True,'query_id':query['id']}

    def ticket_create(self,payload,session):
        with self.db() as db:
            query=self.record(db,'query:',payload.get('query_id'),session)
            if query.get('selected'):raise error('Совпадение уже подтверждено.',409)
            previous,key,digest=self.repeated(db,payload,session)
            for ticket in self.records(db,'ticket:'):
                if ticket['owner']==session['owner'] and ticket['bag_id']==query['bag_id'] and ticket['state']!='closed':return {'ticket_id':ticket['id'],'number':ticket['number']}
            if previous:
                ticket=self.get_meta(db,'event-ticket:'+key);return ticket
            description=str(payload.get('description') or '').strip()
            if not 2<=len(description)<=1000:raise error('Опишите сумку: 2–1000 символов.')
            number=(self.get_meta(db,'ticket-sequence') or 0)+1;self.set_meta(db,'ticket-sequence',number)
            ticket={'id':self.uid('ticket_'),'number':str(number).zfill(5),'owner':session['owner'],'query_id':query['id'],
                    'bag_id':query['bag_id'],'photos':self.photo_ids(db,query['bag_id']),'description':description,
                    'created':time.time(),'state':'open','proposal':None,'events':[{'kind':'submitted','ts':time.time()}]}
            self.set_meta(db,'ticket:'+ticket['id'],ticket)
            result={'ticket_id':ticket['id'],'number':ticket['number']};self.set_meta(db,'event-ticket:'+key,result)
            self.action(db,session,'ticket_created',query['bag_id'],None,None,'Заявка №'+ticket['number']+' сохранена в очереди приложения.',False,key,digest)
            return result

    def ticket_action(self,payload,session):
        with self.db() as db:
            ticket=self.record(db,'ticket:',payload.get('ticket_id'),session)
            previous,key,digest=self.repeated(db,payload,session)
            if previous:return {'ok':True}
            kind=payload.get('kind')
            if ticket['state']=='closed':raise error('Заявка уже завершена.',409)
            if kind=='claim':
                if ticket['state']!='open':raise error('Заявка уже взята в работу.',409)
                ticket['state']='working';ticket['assigned']=session['owner']
            elif kind=='propose':
                if ticket['state'] not in ('working','proposed'):raise error('Сначала возьмите заявку в работу.',409)
                self.catalog_bag(db,payload.get('catalog_id'));ticket['proposal']=payload['catalog_id'];ticket['state']='proposed'
            elif kind=='close':
                if ticket['state']=='open':raise error('Сначала возьмите заявку в работу.',409)
                note=str(payload.get('note') or '').strip()
                if not 2<=len(note)<=1000:raise error('Укажите результат обработки.')
                ticket['state']='closed';ticket['resolution']=note;ticket['closed']=time.time()
            else:raise error('Неизвестное действие.')
            ticket['events'].append({'kind':kind,'ts':time.time()});self.set_meta(db,'ticket:'+ticket['id'],ticket)
            self.action(db,session,'ticket_'+kind,ticket['bag_id'],None,None,'Заявка №'+ticket['number']+': '+kind,False,key,digest)
            return {'ok':True}

    def catalog_save(self,payload,session):
        name=str(payload.get('name') or 'Сумка в каталоге').strip()
        if not 2<=len(name)<=80:raise error('Название: 2–80 символов.')
        with self.db() as db:
            previous,key,digest=self.repeated(db,payload,session)
            if previous:return {'bag_id':previous['bag_id']}
            decoded=self.decode_images(payload.get('images'),reference=True)
            bag_id=payload.get('bag_id')
            if bag_id:
                self.catalog_bag(db,bag_id)
            else:
                bag_id=self.uid('catalog_');flight=payload.get('flight') or ''
                if flight and flight not in {r[0] for r in db.execute('SELECT id FROM flights')}:raise error('Неизвестный рейс.')
                db.execute('INSERT INTO bags VALUES(?,?,?,?,?,?,0)',(bag_id,'catalog',name,flight,0,time.time()))
            added=[self.add_photo(db,bag_id,data,features,False) for data,features in decoded]
            info=self.get_meta(db,'catalog:'+bag_id) or {'origin':'manual','source_id':bag_id}
            if 'reference_audit' in info:
                info['reference_audit']['accepted_photo_ids'].extend(added)
                # Only audited detection rejections can be repaired by adding a
                # separately validated view. Unknown legacy/indexing errors stay closed.
                if all(v['stage']=='detection' for v in info['reference_audit']['excluded']):info['status']='ready'
                info['views']=len(info['reference_audit']['accepted_photo_ids'])+len(info['reference_audit']['excluded'])
            info.update(status='error' if info.get('status')=='error' else 'ready',signature=self.engine.signature);self.set_meta(db,'catalog:'+bag_id,info)
            self.action(db,session,'catalog_added',bag_id,None,None,'Добавлены фото каталога.',False,key,digest)
            return {'bag_id':bag_id}

    def catalog_plan(self,payload,session):
        with self.db() as db:
            self.catalog_bag(db,payload.get('bag_id'));previous,key,digest=self.repeated(db,payload,session)
            if previous:return {'ok':True}
            flight=payload.get('flight')
            if flight not in {r[0] for r in db.execute('SELECT id FROM flights')}:raise error('Выберите рейс.')
            if db.execute('SELECT 1 FROM observations WHERE bag_id=?',(payload['bag_id'],)).fetchone():raise error('Нельзя менять маршрут после наблюдений.',409)
            db.execute('UPDATE bags SET flight=? WHERE id=?',(flight,payload['bag_id']))
            self.action(db,session,'planned',payload['bag_id'],None,None,'Администратор назначил тестовый рейс.',False,key,digest)
            return {'ok':True}

    def catalog_import(self,payload,session):
        # Only an offline administrator uses this domain operation, no public HTTP route.
        source=payload['source_id'];bag_id='catalog_'+hashlib.sha256(source.encode()).hexdigest()[:24]
        with self.db() as db:
            info=self.get_meta(db,'catalog:'+bag_id)
            if info and info.get('content_hash')!=payload['content_hash']:raise error('Источник изменился. Требуется явное обновление.',409)
            if info and info.get('signature')!=self.engine.signature:raise error('Требуется отдельное обновление признаков этого источника.',409)
            if info and info.get('signature')==self.engine.signature:return {'bag_id':bag_id,'status':info['status'],'duplicate':True}
        decoded=self.decode_images(payload['images'])
        with self.db() as db:
            db.execute('INSERT OR IGNORE INTO bags VALUES(?,?,?,?,?,?,0)',(bag_id,'catalog',payload['name'],'',0,time.time()))
            photo_ids=[self.add_photo(db,bag_id,data,features,False) for data,features in decoded]
            info={k:v for k,v in payload.items() if k!='images'}
            info.update(self.catalog_reference_audit(decoded,photo_ids,payload))
            self.set_meta(db,'catalog:'+bag_id,info)
            self.action(db,session,'catalog_imported',bag_id,None,None,'Импорт: '+source,False)
            return {'bag_id':bag_id,'status':info['status'],'errors':info['errors'],'reference_audit':info['reference_audit'],'duplicate':False}

    def catalog_reference_audit(self,decoded,photo_ids,payload):
        # A rejected view must never enter retrieval. It does not invalidate other
        # independently validated views. Decode/extraction failures still abort the
        # entire transaction; only completed, explicitly rejected detections land here.
        accepted=[];excluded=[]
        names=payload.get('files') or payload.get('photos') or []
        for index,((_,features),photo_id) in enumerate(zip(decoded,photo_ids)):
            try:self.engine.validate_reference(features)
            except ValueError as exc:
                reason='object_not_detected' if not features.get('object_found') else 'multiple_objects' if features.get('multiple_objects') else 'reference_invalid'
                excluded.append({'photo_id':photo_id,'file':names[index] if index<len(names) else str(index+1),
                                 'stage':'detection' if reason!='reference_invalid' else 'reference_validation','code':reason,'message':str(exc)})
            else:accepted.append(photo_id)
        return {'signature':self.engine.signature,'status':'ready' if accepted and all(v['stage']=='detection' for v in excluded) else 'error',
                'errors':[row['message'] for row in excluded],'views':len(decoded),
                'reference_audit':{'version':1,'accepted_photo_ids':accepted,'excluded':excluded}}

    def catalog_photo_bytes(self,row):
        return bytes(row['data'])

    def catalog_reindex(self,payload,session):
        # Explicit offline operation only. Recompute from the original import,
        # check its bytes, update existing IDs atomically, never append or delete.
        source=payload['source_id'];bag_id='catalog_'+hashlib.sha256(source.encode()).hexdigest()[:24]
        with self.db() as db:
            info=self.get_meta(db,'catalog:'+bag_id)
            photos=db.execute('SELECT * FROM photos WHERE bag_id=? ORDER BY rowid',(bag_id,)).fetchall()
        if not info:raise error('Источник ещё не импортирован: '+source,404)
        if info.get('content_hash')!=payload['content_hash']:raise error('Исходные фотографии изменились: '+source,409)
        if info.get('signature')!=self.engine.signature:raise error('Модель изменилась; это отдельная миграция признаков.',409)
        if len(photos)!=len(payload['images']):raise error('Состав фотографий изменился. Нужна отдельная проверка.',409)
        decoded=self.decode_images(payload['images'])
        for row,(data,_) in zip(photos,decoded):
            if hashlib.sha256(self.catalog_photo_bytes(row)).digest()!=hashlib.sha256(data).digest():
                raise error('Сохранённое фото не совпадает с исходным импортом. Обновление отменено.',409)
        updated={**info,**self.catalog_reference_audit(decoded,[p['id'] for p in photos],payload)}
        with self.db() as db:
            if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
            if self.get_meta(db,'catalog:'+bag_id)!=info or [dict(p) for p in db.execute('SELECT * FROM photos WHERE bag_id=? ORDER BY rowid',(bag_id,))]!=[dict(p) for p in photos]:
                raise error('Объект изменился во время проверки. Повторите операцию.',409)
            changed=updated!=info or any(json.loads(p['features'])!=f for p,(_,f) in zip(photos,decoded))
            if changed:
                for row,(_,features) in zip(photos,decoded):db.execute('UPDATE photos SET features=? WHERE id=?',(json.dumps(features),row['id']))
                self.set_meta(db,'catalog:'+bag_id,updated)
                self.action(db,session,'catalog_reindexed',bag_id,None,None,'Проверены ракурсы: '+source,False)
        return {'bag_id':bag_id,'status':updated['status'],'reference_audit':updated['reference_audit'],'errors':updated['errors'],'duplicate':not changed}

    def bag_view(self, db, bag):
        result={k:bag[k] for k in ('id','name','flight','demo','created')}
        result['photos']=self.photo_ids(db,bag['id']);result['catalog']=self.get_meta(db,'catalog:'+bag['id'])
        if bag['owner'].startswith('guest:'):
            link=self.personal_link(db,bag['id']);result['link']=link
            result['linked_bag']=self.bag_view(db,self.catalog_bag(db,link['catalog_id'])) if link else None
            result['route']=self.route_view(db,link['catalog_id']) if link else None
            if link:result['flight']=result['linked_bag']['flight']
        return result

    def route_view(self,db,bag_id):
        bag=self.catalog_bag(db,bag_id)
        observations=[]
        for row in db.execute("SELECT id,ts,zone,source,photo_id,result FROM observations WHERE bag_id=? AND result='confirmed' AND demo=0 ORDER BY ts DESC,rowid DESC",(bag_id,)):
            item=dict(row);observations.append(item)
        confirmed_ids={o['id'] for o in observations}
        alerts=[{k:r[k] for k in ('id','kind','created','restored','state','reason')} for r in db.execute("SELECT * FROM alerts WHERE bag_id=? AND kind!='identity' ORDER BY created DESC",(bag_id,)) if r['observation_id'] in confirmed_ids]
        history=[]
        for row in db.execute("SELECT id,ts,zone,photo_id,result FROM observations WHERE bag_id=? AND result IN ('confirmed','retracted') AND demo=0 ORDER BY ts DESC,rowid DESC",(bag_id,)):
            item=dict(row);item['corrected']=row['result']=='retracted';history.append(item)
        return {'catalog_id':bag_id,'flight':bag['flight'],'observations':observations,'alerts':alerts,'history':history}

    @staticmethod
    def offered_candidates(query):
        # Group views defensively, preserve real scores, never auto-confirm.
        grouped={}
        for candidate in query['candidates']:
            identity=candidate['bag_id']
            if identity not in grouped or candidate['score']>grouped[identity]['score']:
                grouped[identity]=candidate
        return sorted(grouped.values(),key=lambda c:(-c['score'],c['bag_id']))[:3]

    def query_view(self,db,query):
        result={k:v for k,v in query.items() if k!='owner'}
        if not result.get('source'):
            photo=db.execute('SELECT id,features FROM photos WHERE bag_id=? ORDER BY rowid LIMIT 1',(query['bag_id'],)).fetchone()
            if photo:
                features=json.loads(photo['features']);result['source']={'photo_id':photo['id'],**features.get('image',{})};result['regions']=features.get('regions',[])
        result['candidates']=[{**candidate,'bag':self.bag_view(db,self.catalog_bag(db,candidate['bag_id']))} for candidate in self.offered_candidates(query)]
        if query['result']=='unknown' and not query.get('reason'):
            row=db.execute('SELECT features FROM photos WHERE bag_id=? ORDER BY rowid LIMIT 1',(query['bag_id'],)).fetchone()
            features=json.loads(row[0]) if row else {}
            result['reason']='object_not_found' if not features.get('object_found') else 'multiple_objects' if features.get('multiple_objects') else 'low_similarity'
        if not query.get('selected') and result.get('reason')=='multiple_objects' and not query.get('source',{}).get('region'):
            result['selection_required']=True;result['candidates']=[]
        result['selected_bag']=self.bag_view(db,self.catalog_bag(db,query['selected'])) if query.get('selected') else None
        result['route']=self.route_view(db,query['selected']) if query.get('selected') else None
        return result

    def ticket_view(self,db,ticket,admin=False):
        result={k:v for k,v in ticket.items() if k not in ('owner','assigned')}
        if ticket.get('proposal'):result['proposed_bag']=self.bag_view(db,self.catalog_bag(db,ticket['proposal']))
        if admin:result['query']=self.query_view(db,self.record(db,'query:',ticket['query_id'],{'role':'staff'}))
        return result

    def user_state(self,payload,session):
        with self.db() as db:
            bags=[self.bag_view(db,r) for r in db.execute('SELECT * FROM bags WHERE owner=? ORDER BY created',(session['owner'],)) if not self.get_meta(db,'personal-deleted:'+r['id'])]
            active_ids={b['id'] for b in bags}
            queries=[self.query_view(db,q) for q in self.records(db,'query:') if q['owner']==session['owner'] and q['bag_id'] in active_ids]
            tickets=[self.ticket_view(db,t) for t in self.records(db,'ticket:') if t['owner']==session['owner'] and t['bag_id'] in active_ids]
            actions=[{k:r[k] for k in ('id','kind','ts','note','bag_id')} for r in db.execute('SELECT * FROM actions WHERE actor=? ORDER BY ts DESC',(session['owner'],)) if r['bag_id'] in active_ids]
            return {'mode':'user','bags':bags,'queries':queries,'tickets':tickets,'actions':actions,'flights':[dict(r) for r in db.execute('SELECT * FROM flights')],'zones':self.zone_list(db),'server_time':time.time(),'matching':self.engine.status()}

    def zone_list(self,db):return [dict(r) for r in db.execute('SELECT * FROM zones')]

    def admin_state(self,payload,session):
        from .store import Store
        state=Store.snapshot(self,session,sweep=False)
        state['bags']=[b for b in state['bags'] if self.is_catalog(b)]
        identities={b['id'] for b in state['bags']}
        for table in ('observations','alerts','actions'):
            state[table]=[row for row in state[table] if not row['demo'] and (row.get('bag_id') is None or row['bag_id'] in identities)]
        with self.db() as db:
            for observation in state['observations']:observation['correction']=self.get_meta(db,'observation-correction:'+observation['id'])
            for bag in state['bags']:bag['catalog']=self.get_meta(db,'catalog:'+bag['id'])
            state['tickets']=[self.ticket_view(db,t,True) for t in self.records(db,'ticket:')]
            state['mode']='admin';state['queries']=[]
        return state

    def product_get(self,payload,session):
        with self.db() as db:
            kind=payload.get('kind');identity=payload.get('id')
            if kind=='bags':
                bag=self.catalog_bag(db,identity) if session['role']=='staff' else self.own_bag(db,identity,session)
                return self.bag_view(db,bag)
            if kind in ('queries','tickets'):
                record=self.record(db,'query:' if kind=='queries' else 'ticket:',identity,session)
                return self.query_view(db,record) if kind=='queries' else self.ticket_view(db,record,session['role']=='staff')
            raise error('Запись не найдена.',404)

    def product_photo(self,photo_id,session):
        with self.db() as db:
            photo=db.execute('SELECT * FROM photos WHERE id=?',(photo_id,)).fetchone()
            if not photo:raise error('Фото не найдено.',404)
            if session['role']!='staff':
                own=db.execute('SELECT 1 FROM bags WHERE id=? AND owner=?',(photo['bag_id'],session['owner'])).fetchone()
                own=own and not self.get_meta(db,'personal-deleted:'+str(photo['bag_id']))
                allowed=set()
                for query in self.records(db,'query:'):
                    if query['owner']!=session['owner'] or self.get_meta(db,'personal-deleted:'+query['bag_id']):continue
                    for candidate in query['candidates']:allowed.update(self.photo_ids(db,candidate['bag_id']))
                    if query.get('selected'):
                        route=self.route_view(db,query['selected']);allowed.update(o['photo_id'] for o in route['observations'])
                for ticket in self.records(db,'ticket:'):
                    if ticket['owner']==session['owner'] and not self.get_meta(db,'personal-deleted:'+ticket['bag_id']) and ticket.get('proposal'):allowed.update(self.photo_ids(db,ticket['proposal']))
                if not own and photo_id not in allowed:raise error('Фото не найдено.',404)
            return photo['data']
