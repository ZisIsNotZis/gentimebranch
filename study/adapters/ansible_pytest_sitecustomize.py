"""Use repository-relative pytest node IDs with the adapted Ansible environment."""
import os

if os.path.isfile("/app/bin/ansible-test"):
    opts = os.environ.get("PYTEST_ADDOPTS", "")
    if "--rootdir" not in opts:
        os.environ["PYTEST_ADDOPTS"] = (opts + " --rootdir=/app").strip()
