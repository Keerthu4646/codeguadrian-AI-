# RAG knowledge documents (Phase 4, section 4.6)

Save each document as Markdown (.md) or text (.txt). Put the source URL or title on the first line,
for example:  `Source: https://owasp.org/Top10/A03_2021-Injection/`

| Folder | What to put here | Metadata to record |
|---|---|---|
| owasp/ | OWASP Top 10 pages and relevant cheat sheets (SQL injection, OS command injection, secrets, deserialisation, cryptographic storage) | owasp_id, topic |
| cwe/ | One file per CWE: CWE-89, CWE-78, CWE-798, CWE-502, CWE-328, CWE-476, CWE-193, CWE-772, CWE-1188 (the ones in ground_truth.csv) | cwe_id, severity hint |
| python_secure_coding/ | Python secure-coding guidance (subprocess, sqlite3/DB-API parameters, pickle, hashlib, secrets) | language=python |
| org_standards/ | Your organisation's coding standards (sample from the trainer) | rule_id, mandatory |
| remediation/ | Before/after fix examples, one pair per file | cwe_id, language |

Write the content in your own notes or copy only what the source's licence allows; keep the source line.
