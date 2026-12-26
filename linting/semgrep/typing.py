from typing import cast as narrow
from typing_extensions import cast as other_cast

# ruleid: no-cast
value = narrow(str, raw)
# ruleid: no-cast
other = other_cast(str, raw)
# ok: no-cast
value = str(raw)
