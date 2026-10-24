"""Short-lived photo capabilities; persisted session/owner checked on every use."""
import hashlib
import hmac
import time
import urllib.parse
from backend.store import DomainError

def media_mac(secret, photo_id, digest, expires):
    message = f'bagvision-photo-v1\n{photo_id}\n{digest}\n{expires}'.encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def photo_urls(state, token, secret):
    digest = hashlib.sha256(token.encode()).hexdigest()
    expires = (int(time.time()) // 300 + 2) * 300
    identities = {identity for bag in state['bags'] for identity in bag['photos']}
    identities.update(o['photo_id'] for o in state['observations'] if o.get('photo_id'))
    return {identity: '/api/photos/' + urllib.parse.quote(identity, safe='') + '?' + urllib.parse.urlencode({
        's': digest, 'e': str(expires), 'a': media_mac(secret, identity, digest, expires)}) for identity in identities}


def media_digest(secret, photo_id, query):
    digest, expires, signature = query.get('s', ''), query.get('e', ''), query.get('a', '')
    try:
        expiry = int(expires)
    except (ValueError, TypeError):
        raise DomainError('Фотография недоступна. Обновите страницу.', 401) from None
    if (len(digest) != 64 or len(signature) != 64
            or any(c not in '0123456789abcdef' for c in digest + signature)
            or expiry < time.time() or expiry > time.time() + 601
            or not hmac.compare_digest(signature, media_mac(secret, photo_id, digest, expires))):
        raise DomainError('Фотография недоступна. Обновите страницу.', 401)
    return digest
