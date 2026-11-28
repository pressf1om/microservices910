from common.config import SERVICE_NAMES, Settings


def test_default_local_database_cannot_be_shared_between_contexts():
    urls = {Settings(_env_file=None, service_name=name).database_url
            for name in SERVICE_NAMES if name != "max_gateway"}
    assert len(urls) == 9
    assert Settings(_env_file=None, service_name="max_gateway").database_url == ""
