Source: https://owasp.org/Top10/A02_2021-Cryptographic_Failures/
owasp_id: A02:2021
topic: cryptography
language: any
# OWASP Top 10 A02:2021 – Cryptographic Failures
This category covers missing or weak cryptography: old algorithms such as MD5 and SHA-1, passwords
stored with fast unsalted hashes, hard-coded or default keys, and data sent without encryption.
Passwords must be stored with adaptive salted functions (Argon2, scrypt, bcrypt, PBKDF2). Keys must
come from a key-management service, not source code. Related CWEs: CWE-327, CWE-328, CWE-916, CWE-321.
