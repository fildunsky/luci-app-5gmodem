"""Access to one 5gmodem Web installation, independent of modem accounts."""
from hashlib import pbkdf2_hmac
from hmac import compare_digest
from pathlib import Path
from secrets import token_bytes
from tempfile import NamedTemporaryFile


class Access:
    def __init__(self, path):
        self.path = Path(path)

    def state(self):
        try:
            return 'open' if self.path.read_bytes() == b'open\n' else 'password'
        except FileNotFoundError:
            return 'setup'

    def verify(self, password):
        if not isinstance(password, str) or len(password) > 512:
            return False
        state = self.state()
        if state == 'open':
            return True
        if state != 'password' or not password:
            return False
        record = self.path.read_bytes()
        if len(record) != 48:
            return False
        return compare_digest(record[16:], self._key(password, record[:16]))

    @staticmethod
    def _key(password, salt):
        return pbkdf2_hmac("sha256", password.encode(), salt, 600000)

    def save(self, password):
        if not isinstance(password, str) or len(password) > 512:
            raise ValueError('Invalid password')
        salt = token_bytes(16)
        data = salt + self._key(password, salt) if password else b'open\n'
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as handle:
            temp = Path(handle.name)
            try:
                handle.write(data)
                handle.close()
                temp.replace(self.path)
            finally:
                temp.unlink(missing_ok=True)
