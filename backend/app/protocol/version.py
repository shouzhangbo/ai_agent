def parse_version(version: str) -> tuple[int, int]:
    major, minor = version.split(".")[:2]
    return int(major), int(minor)


def compatible(server: str, client: str) -> bool:
    """Support {N, N-1} within the same MAJOR."""
    server_major, server_minor = parse_version(server)
    client_major, client_minor = parse_version(client)
    if server_major != client_major:
        return False
    return abs(server_minor - client_minor) <= 1
