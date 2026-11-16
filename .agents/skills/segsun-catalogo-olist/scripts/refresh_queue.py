"""Reconcile stale local requests from fresh ERP reads; never write the ERP."""
import time
from pathlib import Path
from catalog import atomic_save

def refresh_queue(client, store, root, pending_tag):
    root=Path(root); started=int(time.time())
    summary=store.summary(started)
    if summary.get('active_job'):
        return {'retired':[], 'skipped':'active_job'}
    report={'at':started,'retired':[],'retained':[],'observations':[]}
    for job in store.list_jobs(limit=1000):
        if job.get('origin')=='manual' or job['status']=='processing':continue
        folder=root/'jobs'/f"{job['job_id']:06}-{job['product_id']}"
        # A journal means the writer must reconcile the exact plan, even if tags changed.
        if list(folder.rglob('attempt.json')):
            report['retained'].append({'job_id':job['job_id'],'reason':'write_journal'})
            continue
        tags=client.tags(job['product_id'])
        if str(pending_tag) in tags:continue
        product=client.product(job['product_id'])
        tags=client.tags(job['product_id'])
        if str(pending_tag) in tags or list(folder.rglob('attempt.json')):continue
        audit={'job_id':job['job_id'],'product_id':job['product_id'],'sku':product.get('codigo'),
               'tags':tags,'images':len(product.get('anexos',[])),'read_started_at':started,
               'product':product,'no_write_journal':True}
        evidence=root/'queue-refresh'/str(started)/f"{job['job_id']}.json"
        atomic_save(evidence,audit)
        result=store.retire_removed_tag(job['job_id'],started,int(time.time()),
             'Tag de produção ausente em releitura; trabalho externo preservado. Evidência: '+str(evidence))
        report['observations'].append(audit)
        if result:report['retired'].append({'job_id':job['job_id'],'sku':product.get('codigo')})
    atomic_save(root/'queue-refresh'/'latest.json',report)
    return {k:v for k,v in report.items() if k!='observations'}
