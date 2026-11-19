import pytest
from pydantic import ValidationError
from app.clusters import gitops_owner
from app.config import Settings
from .test_clusters import config


def test_public_capabilities_do_not_expose_credentials(tmp_path):
    cfg = config(tmp_path)
    assert cfg.public()['execution_configured'] is False
    configured = cfg.model_copy(update={'write_token_file':'/private/token','sandbox_server':'https://private-api'})
    assert configured.public()['execution_configured'] is True
    assert '/private/token' not in str(configured.public()) and 'private-api' not in str(configured.public())

@pytest.mark.parametrize('meta,expected', [({'labels':{'argocd.argoproj.io/instance':'app'}},'ArgoCD'),
    ({'annotations':{'helm.toolkit.fluxcd.io/name':'app'}},'Flux')])
def test_gitops_template_markers_detected(meta,expected):
    assert expected in gitops_owner({'spec':{'template':{'metadata':meta}}})
    assert gitops_owner({'spec':{'template':{'metadata':{'labels':{'app':'ordinary'}}}}}) == []

@pytest.mark.parametrize('interval',[0,61,-1])
def test_watcher_interval_bounded(interval):
    with pytest.raises(ValidationError): Settings(watcher_poll_seconds=interval)
