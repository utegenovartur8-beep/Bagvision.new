'use strict';
// Official USD inputs checked 2026-10-24; all workload/time/FX inputs are assumptions.
(function(root){
 const defaults={hourCost:1000,catalogHours:8,setupHours:4,trainingHours:2,reviewHours:4,supportHours:4,maintenanceHours:2,
  trialPrice:30000,monthlyPrice:12000,trialPhotos:300,trialCases:200,trialCatalogPhotos:100,photosPerCase:3,catalogPhotos:100,featureKB:18,photoMB:1,retentionMonths:3,
  trialTabHours:20,trialAggregateMB:1,smallCases:100,smallTabHours:20,smallAggregateMB:1,
  mediumCases:600,mediumTabHours:176,mediumAggregateMB:5,largeCases:3000,largeTabHours:704,largeAggregateMB:20,
  viewsPerCase:8,roiPerCase:0,extraCallsPerCase:3,pollSeconds:5,responseMB:.05,newCpuSeconds:10,newElapsedSeconds:15,
  searchCpuSeconds:.05,searchElapsedSeconds:.3,readCpuSeconds:.05,readElapsedSeconds:.3,memoryGB:2,
  usdRub:100,vercelBaseUsd:20,vercelCreditUsd:20,databaseBaseUsd:25,cpuUsd:.128,memoryUsd:.0106,
  invocationsUsd:.6,storageIncludedGB:100,storageUsd:.0213,egressIncludedGB:250,egressUsd:.09,
  originIncludedGB:10,originUsd:.06,integrationHours:40};
 function validate(values){
  const result={...defaults,...values};
  for(const [key,value] of Object.entries(result)){
   if(value===null||String(value).trim()===''||!Number.isFinite(Number(value))||Number(value)<0||Number(value)>1e8)throw new Error('Допущения должны быть конечными неотрицательными числами; проверьте пустые поля.');
   result[key]=Number(value);
  }
  if(result.pollSeconds<=0||result.retentionMonths<=0)throw new Error('Интервал обновления и горизонт хранения должны быть больше нуля.');
  for(const key of ['smallCases','mediumCases','largeCases','trialPhotos','trialCases','trialCatalogPhotos','catalogPhotos','viewsPerCase','extraCallsPerCase'])if(!Number.isInteger(result[key]))throw new Error('Количество снимков, обращений и просмотров должно быть целым.');
  return result;
 }
 function costs(v,work){
  const refreshes=work.tabHours*3600/v.pollSeconds;
  const roiRuns=work.cases*v.roiPerCase;
  const photoViews=work.cases*v.viewsPerCase;
  const photoDownloads=photoViews+roiRuns;
  const otherCalls=refreshes+photoViews+roiRuns+work.cases*v.extraCallsPerCase;
  const processedPhotos=work.photos+(work.initialNewPhotos||0);
  const calls=processedPhotos+work.cases+otherCalls;
  const modelRuns=processedPhotos+roiRuns;
  const cpuHours=(modelRuns*v.newCpuSeconds+work.cases*v.searchCpuSeconds+otherCalls*v.readCpuSeconds)/3600;
  const memoryHours=v.memoryGB*(modelRuns*v.newElapsedSeconds+work.cases*v.searchElapsedSeconds+otherCalls*v.readElapsedSeconds)/3600;
  const cpuUsd=cpuHours*v.cpuUsd,memoryUsd=memoryHours*v.memoryUsd;
  // Charge all calls conservatively; do not assume the Hobby allowance in commercial use.
  const invocationUsd=calls/1e6*v.invocationsUsd;
  const storedGB=((work.catalogPhotos??v.catalogPhotos)+work.photos*work.retentionMonths)*v.photoMB/1000;
  const imageEgressGB=photoDownloads*v.photoMB/1000;
  const featureMB=((work.catalogPhotos??v.catalogPhotos)+work.photos*work.retentionMonths)*v.featureKB/1000;
  const aggregateMB=featureMB+work.aggregateMB;
  const aggregateEgressGB=calls*aggregateMB/1000;
  const sourceEgressGB=imageEgressGB+aggregateEgressGB;
  const originGB=(calls-photoViews)*v.responseMB/1000+photoViews*v.photoMB/1000;
  const originUsd=Math.max(0,originGB-v.originIncludedGB)*v.originUsd;
  const vercelExtraUsd=Math.max(0,cpuUsd+memoryUsd+invocationUsd+originUsd-v.vercelCreditUsd);
  const storageExtraUsd=Math.max(0,storedGB-v.storageIncludedGB)*v.storageUsd;
  const egressExtraUsd=Math.max(0,sourceEgressGB-v.egressIncludedGB)*v.egressUsd;
  const base=(v.vercelBaseUsd+v.databaseBaseUsd)*v.usdRub;
  const extra=(vercelExtraUsd+storageExtraUsd+egressExtraUsd)*v.usdRub;
  const labor=work.hours*v.hourCost;
  const total=base+extra+labor;
  return {...work,aggregateMB,otherMetadataMB:work.aggregateMB,processedPhotos,modelRuns,roiRuns,featureMB,refreshes,photoViews,calls,cpuHours,memoryHours,storedGB,imageEgressGB,aggregateEgressGB,sourceEgressGB,
   base,extra,labor,total,balance:work.revenue-total,cpuGross:cpuUsd*v.usdRub,memoryGross:memoryUsd*v.usdRub,
   vercelExtra:vercelExtraUsd*v.usdRub,storageExtra:storageExtraUsd*v.usdRub,egressExtra:egressExtraUsd*v.usdRub,
   withinVolume:work.photos<=3000&&storedGB<=10&&v.catalogPhotos<=1000};
 }
 function calculateTeam(values={}){
  const v=validate(values),monthlyHours=v.supportHours+v.maintenanceHours;
  const trialHours=v.catalogHours+v.setupHours+v.trainingHours+v.reviewHours+monthlyHours;
  const trial=costs(v,{name:'Пробное внедрение · 4 недели',cases:v.trialCases,catalogPhotos:v.trialCatalogPhotos,initialNewPhotos:v.trialCatalogPhotos,photos:v.trialPhotos,tabHours:v.trialTabHours,aggregateMB:v.trialAggregateMB,retentionMonths:1,hours:trialHours,revenue:v.trialPrice});
  const scenarios=['small','medium','large'].map((key,i)=>costs(v,{name:['Короткие сеансы','Одно окно в рабочие смены','Несколько рабочих окон'][i],cases:v[key+'Cases'],photos:v[key+'Cases']*v.photosPerCase,tabHours:v[key+'TabHours'],aggregateMB:v[key+'AggregateMB'],retentionMonths:v.retentionMonths,hours:monthlyHours,revenue:v.monthlyPrice}));
  const inferenceGross=(v.newCpuSeconds*v.cpuUsd+v.memoryGB*v.newElapsedSeconds*v.memoryUsd)/3600*v.usdRub;
  return {assumptions:v,trial,scenarios,inferenceGross,integrationLabor:v.integrationHours*v.hourCost};
 }
 const api={defaults,calculateTeam};
 if(typeof module!=='undefined')module.exports=api;else root.BagVisionEconomics=api;
})(globalThis);
