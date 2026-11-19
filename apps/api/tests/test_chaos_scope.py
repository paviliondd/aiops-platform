import importlib.util
from pathlib import Path
from types import SimpleNamespace
import pytest

spec=importlib.util.spec_from_file_location('chaos_lab',Path(__file__).resolve().parents[3]/'scripts/verify_chaos_lab.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_only_dedicated_local_lab_scope_allowed():
    module.validate_scope('https://127.0.0.1:6443',SimpleNamespace(server='https://127.0.0.1:6443',namespaces=('aiops-lab',),environment='dev'))

@pytest.mark.parametrize('change',[{'environment':'production'},{'namespaces':('shop',)},{'namespaces':('aiops-lab','shop')},{'server':'https://api.example:6443'}])
def test_reject_remote_production_or_wider_scope(change):
    cfg={'server':'https://127.0.0.1:6443','namespaces':('aiops-lab',),'environment':'dev',**change}
    with pytest.raises(ValueError):module.validate_scope('https://127.0.0.1:6443',SimpleNamespace(**cfg))
