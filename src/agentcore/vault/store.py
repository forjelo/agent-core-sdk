from __future__ import annotations
import base64, hashlib, os, sqlite3, time, uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from cryptography.fernet import Fernet

@dataclass(frozen=True)
class SecretRef:
    id: str
    name: str

class AgentVault:
    """Encrypted secret store. Agent-facing API returns references, not plaintext."""
    SERVICE="agent-core-sdk"
    def __init__(self, db_path: str|Path, key: bytes|None=None, *, keyring_id: str|None=None):
        self.db_path=str(db_path); Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._keyring_id=keyring_id
        if key is None and keyring_id:
            try:
                import keyring
                stored=keyring.get_password(self.SERVICE, keyring_id)
                key=stored.encode() if stored else None
            except Exception: key=None
        if key is None: raise ValueError("Vault key required or unavailable from OS keyring")
        self._fernet=Fernet(key)
        self._db=sqlite3.connect(self.db_path)
        self._db.execute("CREATE TABLE IF NOT EXISTS secrets(id TEXT PRIMARY KEY,name TEXT UNIQUE NOT NULL,ciphertext BLOB NOT NULL,created_at REAL NOT NULL)")
        self._db.commit()

    @staticmethod
    def generate_key() -> bytes: return Fernet.generate_key()

    @staticmethod
    def store_key_in_keyring(keyring_id: str, key: bytes):
        import keyring
        keyring.set_password(AgentVault.SERVICE, keyring_id, key.decode())

    def put(self, name: str, value: str) -> SecretRef:
        sid=str(uuid.uuid4()); ct=self._fernet.encrypt(value.encode())
        self._db.execute("INSERT INTO secrets(id,name,ciphertext,created_at) VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext",(sid,name,ct,time.time()))
        self._db.commit(); row=self._db.execute("SELECT id FROM secrets WHERE name=?",(name,)).fetchone()
        return SecretRef(row[0], name)

    def list_refs(self) -> list[SecretRef]:
        rows=self._db.execute("SELECT id,name FROM secrets ORDER BY name").fetchall()
        return [SecretRef(row[0], row[1]) for row in rows]

    def ref(self, name: str) -> SecretRef:
        row=self._db.execute("SELECT id FROM secrets WHERE name=?",(name,)).fetchone()
        if not row: raise KeyError(name)
        return SecretRef(row[0],name)

    def _resolve(self, ref: SecretRef) -> str:
        row=self._db.execute("SELECT ciphertext FROM secrets WHERE id=?",(ref.id,)).fetchone()
        if not row: raise KeyError(ref.name)
        return self._fernet.decrypt(row[0]).decode()

    @contextmanager
    def inject_env(self, mapping: dict[str, SecretRef]):
        """Runtime-only injection. Callers receive no secret values; env is restored afterward."""
        old={k:os.environ.get(k) for k in mapping}
        try:
            for env_name, ref in mapping.items(): os.environ[env_name]=self._resolve(ref)
            yield
        finally:
            for k,v in old.items():
                if v is None: os.environ.pop(k,None)
                else: os.environ[k]=v
