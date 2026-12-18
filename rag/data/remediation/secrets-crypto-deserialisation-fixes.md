Source: CodeGuardian remediation patterns (written for this project)
topic: remediation
language: python
cwe_id: CWE-798
# Remediation pattern: hard-coded secret
Before: `PAYMENT_API_KEY = "sk_live_..."`
After:  `PAYMENT_API_KEY = os.environ["PAYMENT_API_KEY"]` (value stored in Azure Key Vault)
# Remediation pattern: weak password hash (CWE-328)
Before: `hashlib.md5(pw.encode()).hexdigest()`
After:  `salt = secrets.token_bytes(16); hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 600_000)`
# Remediation pattern: unsafe deserialisation (CWE-502)
Before: `pickle.loads(blob)`
After:  `json.loads(blob)` followed by schema validation
