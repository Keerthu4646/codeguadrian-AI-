Source: https://docs.python.org/3/library/security_warnings.html
topic: python-secure-coding
language: python
# Python secure-coding notes
## subprocess
Prefer `subprocess.run([...], check=True)` with an argument list. `shell=True` with any variable input
enables command injection. Use `shutil.which()` to resolve executables when a full path matters.
## Databases (DB-API)
All DB-API drivers support parameters: `?` for sqlite3, `%s` for psycopg. Pass values as the second
argument of `execute()`; never format them into the SQL string.
## Serialisation
`pickle`, `marshal` and `shelve` are not safe for untrusted data. `yaml.safe_load` is safe; `yaml.load`
without a safe loader is not. `json` is safe for data.
## Secrets and randomness
Use the `secrets` module for tokens and salts, not `random`. Read credentials from environment
variables or a vault.
## Errors
Avoid bare `except:` and `except: pass`; catch specific exceptions and log them so failures are visible.
