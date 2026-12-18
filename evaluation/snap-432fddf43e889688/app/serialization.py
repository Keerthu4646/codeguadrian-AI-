"""Session and password helpers."""
import hashlib
import pickle


def load_session(blob):
    return pickle.loads(blob)


def hash_password(pw):
    return hashlib.md5(pw.encode()).hexdigest()
