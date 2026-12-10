"""Background execution of existing matching jobs; no second metadata queue."""
import json
import os
import threading
from contextlib import contextmanager

from .metadata_diagnostics import unexpected_failure
from .storage import ValidationError

MARKER='automatic-completion'
FIELDS=['cover','release_year','description','genres','original_title']


class AutomaticCompletion:
    def __init__(self,matching,configuration):
        self.matching,self.configuration=matching,configuration
        self._accept=False
        self._stop=threading.Event();self._wake=threading.Event()
        self._thread=None;self._current=None;self._error=None;self._recovered=None

    def enabled(self):return self.configuration.get()['automatic_completion']

    def enqueue(self,ids):
        if not self._accept or not ids or not self.enabled():return None
        job=self.matching.create_enrichment(list(dict.fromkeys(ids)),True,False,{'fields':FIELDS,'provider':'auto'},automatic=True)
        self._wake.set()
        return job['id'] if job else None

    def _jobs(self):
        with self.matching.store._connection() as c:
            if not self.matching._exists(c):return []
            return [dict(r) for r in c.execute("SELECT j.id,r.payload,j.state FROM matching_jobs j JOIN matching_requests r ON r.job_id=j.id AND r.ordinal=-1 AND r.request_key=? ORDER BY j.created_at,j.rowid",(MARKER,))]

    def _mark(self,job,state):
        with self.matching.store._connection(write=True) as c:
            c.execute("UPDATE matching_requests SET payload=? WHERE job_id=? AND ordinal=-1 AND request_key=?",(json.dumps(state),job,MARKER))

    def is_automatic(self,job):
        return any(row['id']==job for row in self._jobs())

    def manual(self,job):
        if self.is_automatic(job):self._mark(job,'manual')

    def pause(self,job=None):
        for row in self._jobs():
            if job is None or row['id']==job:
                self._mark(row['id'],'paused');self.matching.pause(row['id'])
        self._wake.set()

    def resume(self):
        with self.matching.store._connection() as c:
            retryable={row[0] for row in c.execute("SELECT DISTINCT job_id FROM matching_work WHERE state IN ('error','unavailable','not_configured','rate_limited','download_error')")} if self.matching._exists(c) else set()
        for row in self._jobs():
            state=json.loads(row['payload'])
            if state in ('paused','blocked','manual') or state=='done' and row['id'] in retryable:
                self.matching.retry_errors(row['id'])
                self._mark(row['id'],'queued')
        self._error=None;self._wake.set()
        return self.status()

    @contextmanager
    def _lease(self):
        # Serializes workers across multiple portable windows/processes. The
        # normal matching lock still protects each network/apply transaction.
        path=self.matching.store.path.parent/'.automatic-completion.lock'
        with path.open('a+b') as stream:
            stream.seek(0,2)
            if not stream.tell():stream.write(b'0');stream.flush()
            stream.seek(0);acquired=False
            try:
                try:
                    if os.name=='nt':
                        import msvcrt
                        msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                    acquired=True
                except OSError:pass
                yield acquired
            finally:
                if acquired:
                    stream.seek(0)
                    if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                    else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)

    def step(self):
        if self._stop.is_set() or not self.enabled():return False
        with self._lease() as acquired:
            if not acquired:return False
            jobs=self._jobs()
            if any(json.loads(row['payload'])=='blocked' for row in jobs):return False
            row=next((row for row in jobs if json.loads(row['payload'])=='queued'),None)
            if not row:return False
            job=row['id'];self._current=job
            try:
                batch=self.matching.get(job)
                remaining=batch['counts']['pending']+batch['counts']['running']
                if not remaining:self._mark(job,'done');return True
                if batch['state']!='active' or not batch['budget'] or self._recovered!=job:
                    self.matching.resume(job,20000,True,automatic=True);self._recovered=job
                batch=self.matching.next(job,automatic=True)['batch']
                # A manual Stop may arrive while the current request finishes.
                state=next((json.loads(r['payload']) for r in self._jobs() if r['id']==job),'paused')
                if state!='queued':return True
                if batch.get('pause_reason'):self._mark(job,'blocked')
                elif not batch['counts']['pending'] and not batch['counts']['running']:self._mark(job,'done')
                return True
            except ValidationError:
                # Manual matching owns the normal request lock. Yield rather
                # than turn lock contention into a source/network failure.
                return False
            except Exception as error:
                self._error=unexpected_failure(error)
                self.matching.pause(job,self._error);self._mark(job,'blocked')
                return False
            finally:self._current=None

    def status(self):
        jobs=self._jobs()
        chosen=next((row for row in jobs if json.loads(row['payload'])=='blocked'),None)
        if not chosen:chosen=next((row for row in jobs if json.loads(row['payload'])=='queued'),None)
        if not chosen and jobs:
            # A later unsupported/finished import must not hide Resume for an
            # earlier stopped batch. The queue index makes this a cheap EXISTS.
            with self.matching.store._connection() as c:
                chosen=next((row for row in jobs if json.loads(row['payload']) in ('paused','manual') and c.execute("SELECT 1 FROM matching_work WHERE job_id=? AND state IN ('pending','running') LIMIT 1",(row['id'],)).fetchone()),jobs[-1])
        if not chosen:return {'job':None,'enabled':self.enabled(),'error':self._error}
        job=chosen['id']
        with self.matching.store._connection() as c:
            rows=list(c.execute("SELECT state,count(*) FROM matching_work WHERE job_id=? GROUP BY state",(job,)))
            counts=dict(rows);total=sum(counts.values())
            classified=list(c.execute("SELECT state,json_extract(snapshot,'$._completion'),count(*) FROM matching_work WHERE job_id=? GROUP BY state,json_extract(snapshot,'$._completion')",(job,)))
            revision=c.execute("SELECT sum(length(snapshot)+length(message))+sum(CASE WHEN state IN ('pending','running') THEN 0 ELSE ordinal+1 END) FROM matching_work WHERE job_id=?",(job,)).fetchone()[0]
            reason=c.execute("SELECT payload FROM matching_requests WHERE job_id=? AND ordinal=-1 AND request_key='pause-reason'",(job,)).fetchone()
        remaining=counts.get('pending',0)+counts.get('running',0)
        saved_states=('enriched','applied','filled','not_supplied','download_error')
        completed=sum(n for state,primary,n in classified if state in saved_states and primary=='complete')
        partial=sum(n for state,primary,n in classified if state in saved_states and primary=='partial')
        unavailable=sum(n for state,primary,n in classified if state in ('not_configured','unavailable','rate_limited','error') or state in ('download_error','not_supplied') and primary=='empty')
        return dict(job=job,enabled=self.enabled(),state=json.loads(chosen['payload']),total=total,processed=total-remaining,remaining=remaining,
            completed=completed,partial=partial,review=counts.get('review',0),missing=counts.get('missing',0)+counts.get('not_found',0),
            unavailable=unavailable,counts=counts,revision=revision,error=json.loads(reason[0]) if reason else self._error)

    def start(self):
        self._accept=True;self._recovered=None
        if self._thread and self._thread.is_alive():return
        self._stop.clear()
        self._thread=threading.Thread(target=self._loop,name='FeinList completion',daemon=True);self._thread.start()

    def _loop(self):
        while not self._stop.is_set():
            try:progress=self.step()
            except Exception as error:self._error=unexpected_failure(error);progress=False
            self._wake.wait(.1 if progress else 2);self._wake.clear()

    def close(self,wait=False):
        self._stop.set();self._wake.set()
        job=self._current
        if job:self.matching.pause(job)
        if wait and self._thread:self._thread.join(timeout=5)
