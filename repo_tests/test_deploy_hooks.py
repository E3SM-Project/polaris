import argparse
import configparser
import importlib.util
import logging
import os
from types import SimpleNamespace

HOOKS_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'deploy',
    'hooks.py',
)


def test_albany_deploy_gets_its_own_load_scripts_and_shares_software():
    updates = _load_hooks().pre_spack(_ctx(with_albany=True))

    assert updates['spack']['env_name_prefix'] == 'spack_env_albany'
    assert updates['spack']['software'] == {'reuse_existing': True}
    assert updates['project'] == {'load_script_name': 'load_polaris_albany'}


def test_deploy_without_albany_keeps_default_names():
    updates = _load_hooks().pre_spack(_ctx(with_albany=False))

    assert updates == {'spack': {'spack_path': '/spack'}}


def _load_hooks():
    """Import ``deploy/hooks.py``, which is not part of the package"""
    spec = importlib.util.spec_from_file_location('polaris_hooks', HOOKS_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ctx(with_albany):
    """A deploy context for gnu and OpenMPI on Chrysalis"""
    return SimpleNamespace(
        software='polaris',
        machine='chrysalis',
        config={},
        machine_config=configparser.ConfigParser(),
        args=argparse.Namespace(spack_path='/spack', with_albany=with_albany),
        runtime={
            'toolchain': {'pairs': [{'compiler': 'gnu', 'mpi': 'openmpi'}]}
        },
        pins={'spack': {}},
        logger=logging.getLogger('test_deploy_hooks'),
    )
