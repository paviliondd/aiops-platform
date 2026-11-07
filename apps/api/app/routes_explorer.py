from typing import Literal
from fastapi import APIRouter,Depends
from .auth import User,require_role
from .deps import get_audit_service
from .routes_clusters import get_registry,reader_for,checked
from .explorer import inventory,investigate

router=APIRouter(prefix='/api/clusters')

@router.get('/{cluster_id}/workloads')
def workloads(cluster_id:str,namespace:str,user:User=Depends(require_role('viewer')),registry=Depends(get_registry),audit=Depends(get_audit_service)):
    reader=reader_for(cluster_id,user,registry)
    audit.record(user.username,'cluster.inventory_read',cluster_id,{'namespace':namespace})
    return checked(lambda:inventory(reader,namespace))

@router.get('/{cluster_id}/investigate')
def detail(cluster_id:str,namespace:str,kind:Literal['Deployment','StatefulSet','DaemonSet'],name:str,
           user:User=Depends(require_role('viewer')),registry=Depends(get_registry),audit=Depends(get_audit_service)):
    reader=reader_for(cluster_id,user,registry)
    audit.record(user.username,'cluster.relationships_read',cluster_id,{'namespace':namespace,'kind':kind,'name':name})
    return checked(lambda:investigate(reader,namespace,kind,name))
