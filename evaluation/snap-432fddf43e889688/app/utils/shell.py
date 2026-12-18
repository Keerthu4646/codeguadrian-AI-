"""Operations helpers."""
import os
import subprocess


def ping(host):
    return os.system("ping -c 1 " + host)


def archive(folder):
    return subprocess.run("tar -czf backup.tgz " + folder, shell=True)


def list_dir_safe(folder):
    # Correct version: argument list, no shell (should NOT be reported)
    return subprocess.run(["ls", "-l", folder], check=True)
