from infrahub_sdk.checks import InfrahubCheck


class InfrahubCheckDevice(InfrahubCheck):
    query = "check_device"

    def validate(self, data: dict) -> None:
        for edge in data["InfraDevice"]["edges"]:
            device = edge["node"]
            if not device["platform"]["node"]:
                self.log_error(
                    message=f"{device['name']['value']} has no platform",
                    object_id=device["id"],
                    object_type="device",
                )
