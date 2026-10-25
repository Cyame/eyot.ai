"""Test credentials always identify an actual instance in the cloned database."""


def instance_headers(instance):
    assert instance.proxy_token
    return {
        "X-Eyot-Instance-Id": instance.id,
        "Authorization": f"Bearer {instance.proxy_token}",
    }
