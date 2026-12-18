Source: CodeGuardian remediation patterns (written for this project)
topic: remediation
language: python
cwe_id: CWE-89
# Remediation pattern: SQL injection
Before: `conn.execute(f"DELETE FROM users WHERE id = {user_id}")`
After:  `conn.execute("DELETE FROM users WHERE id = ?", (user_id,))`
# Remediation pattern: command injection (CWE-78)
Before: `subprocess.run("tar -czf backup.tgz " + folder, shell=True)`
After:  `subprocess.run(["tar", "-czf", "backup.tgz", folder], check=True)`
