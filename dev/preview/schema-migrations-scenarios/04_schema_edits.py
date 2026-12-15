"""schema-edits: the two files of schemas/, one load each (2-remove-contact.yml states the removal with state: absent)."""

import yaml
from lib import SCHEMAS_DIR, create_branch, load

create_branch("schema-edits")
for name in ["1-site-timezone.yml", "2-remove-contact.yml"]:
    print(name)
    load("schema-edits", yaml.safe_load((SCHEMAS_DIR / name).read_text()))
