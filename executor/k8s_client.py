from functools import lru_cache

from kubernetes import client, config
from kubernetes.config.config_exception import ConfigException


@lru_cache(maxsize=1)
def _load_config() -> None:
    try:
        config.load_incluster_config()
    except ConfigException:
        config.load_kube_config()


def apps_v1() -> client.AppsV1Api:
    _load_config()
    return client.AppsV1Api()


def core_v1() -> client.CoreV1Api:
    _load_config()
    return client.CoreV1Api()