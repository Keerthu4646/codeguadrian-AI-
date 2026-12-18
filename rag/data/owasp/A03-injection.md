Source: https://owasp.org/Top10/A03_2021-Injection/
owasp_id: A03:2021
topic: injection
language: any
# OWASP Top 10 A03:2021 – Injection
Injection covers SQL, NoSQL, OS command, LDAP and expression-language injection, and (in the 2021 list)
cross-site scripting. An application is vulnerable when user-supplied data is not validated, filtered or
kept separate from commands and queries. The preferred defence is a safe API that keeps data and code
apart: parameterised queries, argument lists for processes, and output encoding. Server-side allow-list
validation adds defence in depth. Related CWEs include CWE-89 (SQL) and CWE-78 (OS command).
