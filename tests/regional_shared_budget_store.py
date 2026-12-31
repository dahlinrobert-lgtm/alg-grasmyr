"""Disk-backed, offline Azure-shaped test double, no network."""
from contextlib import contextmanager
import sqlite3
from pathlib import Path
from types import SimpleNamespace
import uuid

from scripts.afo_packed_cloud_candidate import PREFIX
from scripts.regional_shared_budget_r5c import COLLECTION


class DiskContainer:
    account_name=container_name="offline-packed-fixture"
    def __init__(self,path,*,initialize=False):
        self.path=Path(path)
        if initialize:
            with self.path.open("xb"):pass
            with self.tx() as c:
                c.execute("CREATE TABLE blobs (name TEXT PRIMARY KEY, body BLOB, etag INTEGER)")
                c.execute("CREATE TABLE fence (id INTEGER PRIMARY KEY, token TEXT)")
                c.execute("INSERT INTO fence VALUES (1,NULL)")
        if not self.path.is_file():raise ValueError("missing fixture store")

    @contextmanager
    def tx(self):
        c=sqlite3.connect(self.path.resolve().as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=5)
        try:
            c.execute("PRAGMA synchronous=FULL")
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback();raise
        finally:c.close()

    def get_blob_client(self,name):
        if not name.startswith(PREFIX+COLLECTION+"/"):raise ValueError("fixture scope")
        return DiskBlob(self,name)


class DiskLease:
    def __init__(self,container,token):
        self.c,self.token=container,token
    def renew(self,**kw):
        with self.c.tx() as db:
            if db.execute("SELECT token FROM fence WHERE id=1").fetchone()[0]!=self.token:
                raise RuntimeError("lease lost")
    def release(self,**kw):
        with self.c.tx() as db:
            if db.execute("UPDATE fence SET token=NULL WHERE id=1 AND token=?",(self.token,)).rowcount!=1:
                raise RuntimeError("lease lost")


class DiskBlob:
    def __init__(self,c,name):self.c,self.name=c,name
    def upload_blob(self,data,*,overwrite,**kw):
        with self.c.tx() as db:
            if not overwrite:
                db.execute("INSERT INTO blobs VALUES (?,?,1)",(self.name,data))
            else:
                token=db.execute("SELECT token FROM fence WHERE id=1").fetchone()[0]
                if token is None or kw["lease"].token!=token or kw["match_condition"]!="if-match":
                    raise RuntimeError("stale fenced CAS")
                if db.execute("UPDATE blobs SET body=?,etag=etag+1 WHERE name=? AND etag=?",
                    (data,self.name,int(kw["etag"]))).rowcount!=1:raise RuntimeError("stale ETag")
    def download_blob(self,*,offset,length,**kw):
        with self.c.tx() as db:
            row=db.execute("SELECT body,etag FROM blobs WHERE name=?",(self.name,)).fetchone()
            if row is None:raise KeyError(self.name)
        return SimpleNamespace(readall=lambda:row[0][offset:offset+length],properties=SimpleNamespace(etag=str(row[1])))
    def acquire_lease(self,*,lease_duration,**kw):
        assert lease_duration==-1
        token=uuid.uuid4().hex
        with self.c.tx() as db:
            if not db.execute("SELECT 1 FROM blobs WHERE name=?",(self.name,)).fetchone():
                raise RuntimeError("missing head")
            if db.execute("UPDATE fence SET token=? WHERE id=1 AND token IS NULL",(token,)).rowcount!=1:
                raise RuntimeError("leased head")
        return DiskLease(self.c,token)
