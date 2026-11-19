import json
import httpx
import pytest
from app.llm import GroqProvider, LLMGateway, InMemoryUsageStore, parse_providers, LLMError


def test_groq_model_and_key_from_config_with_scrubbed_prompt():
    calls=[]
    def transport(request):
        calls.append(request)
        return httpx.Response(200,json={'choices':[{'message':{'content':'{"root_cause":"unknown","explanation":"Need evidence","confidence":0.1,"actions":[]}'}}], 'usage':{'prompt_tokens':20,'completion_tokens':20}})
    providers=parse_providers(json.dumps([{'provider':'groq','model':'configured-free-model','api_key_env':'GROQ_API_KEY'}]))
    gateway=LLMGateway(providers,InMemoryUsageStore(),impls={'groq':GroqProvider(transport=httpx.MockTransport(transport))},env={'GROQ_API_KEY':'private-key'})
    result=gateway.complete(actor='operator',prompt='password=secret-example',purpose='incident_rca')
    request=calls[0]
    assert request.url.host=='api.groq.com' and request.url.path=='/openai/v1/chat/completions'
    assert json.loads(request.content)['model']=='configured-free-model'
    assert b'secret-example' not in request.content
    assert request.headers['Authorization']=='Bearer private-key'
    assert result['provider']=='groq'
    assert 'private-key' not in str(gateway.status())


def test_groq_missing_key_never_calls_provider():
    calls=[]
    provider=GroqProvider(transport=httpx.MockTransport(lambda req:calls.append(req)))
    config=parse_providers('[{"provider":"groq","model":"from-config","api_key_env":"GROQ_API_KEY"}]')
    gateway=LLMGateway(config,InMemoryUsageStore(),impls={'groq':provider},env={})
    with pytest.raises(LLMError):gateway.complete(actor='operator',prompt='hello')
    assert calls==[]
