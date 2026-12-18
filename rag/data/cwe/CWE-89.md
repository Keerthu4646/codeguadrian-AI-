Source: https://cwe.mitre.org/data/definitions/89.html
cwe_id: CWE-89
owasp_id: A03:2021
topic: sql-injection
language: python
severity_hint: critical
# CWE-89: SQL Injection
## What it is
SQL injection happens when text that a user controls becomes part of the SQL statement itself.
If a query is built with string formatting, concatenation or f-strings, characters such as quotes
let an attacker end the intended value and add their own SQL.
## Impact
An attacker can read data they should not see, change or delete rows, bypass login checks and,
on some databases, run commands on the server.
## How to spot it in Python
Look for `execute()` calls whose SQL string is built with `%`, `+`, `.format()` or an f-string that
includes a variable, for example `"SELECT * FROM users WHERE name = '%s'" % name`.
## Fix
Use parameterised queries so the driver sends the value separately from the SQL. In sqlite3 use `?`
placeholders: `conn.execute("SELECT * FROM users WHERE name = ?", (name,))`. Never quote or escape values
by hand. Table and column names cannot be parameters; pick them from a fixed allow-list.
