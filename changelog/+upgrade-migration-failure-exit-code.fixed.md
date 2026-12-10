Fixed `infrahub upgrade` exiting with code 0 when a database migration failed: it now exits with code 1, so a job that runs it, such as the upgrade hook job of the Helm chart, fails too.
