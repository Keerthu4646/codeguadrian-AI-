Source: Sample organisation coding standard (replace with the trainer-provided standard)
topic: org-standards
language: python
mandatory: true
# Sample organisation coding standards
- ORG-SEC-01 (mandatory): No credentials in source code; all secrets come from Azure Key Vault.
- ORG-SEC-02 (mandatory): All SQL must use parameterised queries.
- ORG-SEC-03 (mandatory): No `shell=True` and no `os.system`.
- ORG-SEC-04 (mandatory): Password hashing uses Argon2 or PBKDF2-SHA256 with at least 600,000 iterations.
- ORG-ERR-01 (mandatory): No bare `except:`; log exceptions with context.
- ORG-DEP-01 (mandatory): No dependency with a known critical or high CVE may be merged.
- ORG-STY-01 (recommended): Functions have at most 5 parameters and about 30 statements.
