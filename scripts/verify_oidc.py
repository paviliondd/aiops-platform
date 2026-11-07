"""Exercise real Keycloak Authorization Code + S256 PKCE without printing tokens."""
import base64
import hashlib
import html
import json
import re
import secrets
from urllib.parse import urlsplit, parse_qs

import httpx
import jwt

BASE='http://localhost:8080/realms/aiops/protocol/openid-connect'
results={}
with httpx.Client(timeout=20,follow_redirects=False,trust_env=False) as client:
    for username,password,role in [('viewer1','viewer123','viewer'),('operator1','operator123','operator'),('approver1','approver123','approver'),('admin1','admin123','admin')]:
        client.cookies.clear()
        verifier=secrets.token_urlsafe(48);state=secrets.token_urlsafe(24)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        params={'client_id':'aiops-web','response_type':'code','redirect_uri':'http://localhost:3000/callback','scope':'openid','state':state,'code_challenge':challenge,'code_challenge_method':'S256'}
        response=client.get(BASE+'/auth',params=params)
        match=re.search(r'<form[^>]+action="([^"]+)"',response.text)
        if not match: raise RuntimeError('Login form unavailable')
        action=html.unescape(match.group(1))
        if urlsplit(action).netloc!='localhost:8080': raise RuntimeError('Unexpected authentication destination')
        # Browsers treat localhost as a secure context; http.cookiejar does not.
        # Local-only protocol harness: permit the local Keycloak Secure cookies.
        for cookie in client.cookies.jar:
            if cookie.domain in ('localhost.local', 'localhost'): cookie.secure=False
        response=client.post(action,data={'username':username,'password':password,'credentialId':''})
        location=response.headers.get('location','');query=parse_qs(urlsplit(location).query)
        assert query.get('state')==[state] and 'code' in query,'Authorization failed'
        response=client.post(BASE+'/token',data={'grant_type':'authorization_code','client_id':'aiops-web','code':query['code'][0],'redirect_uri':'http://localhost:3000/callback','code_verifier':verifier})
        response.raise_for_status();tokens=response.json()
        key=jwt.PyJWKClient(BASE+'/certs').get_signing_key_from_jwt(tokens['access_token']).key
        claims=jwt.decode(tokens['access_token'],key,algorithms=['RS256'],issuer='http://localhost:8080/realms/aiops',options={'verify_aud':False})
        assert claims['azp']=='aiops-web' and role in claims['realm_access']['roles']
        api_response=client.get('http://localhost:8000/api/me',headers={'Authorization':'Bearer '+tokens['access_token']})
        assert api_response.status_code==200 and api_response.json()['role']==role
        admin_check=client.get('http://localhost:8000/api/secure/admin',headers={'Authorization':'Bearer '+tokens['access_token']})
        assert admin_check.status_code==(200 if role=='admin' else 403)
        replay=client.post(BASE+'/token',data={'grant_type':'authorization_code','client_id':'aiops-web','code':query['code'][0],'redirect_uri':'http://localhost:3000/callback','code_verifier':verifier})
        assert replay.status_code==400
        logout=client.get(BASE+'/logout',params={'id_token_hint':tokens['id_token'],'client_id':'aiops-web','post_logout_redirect_uri':'http://localhost:3000/'})
        assert logout.status_code in (302,303)
        results[role]={'pkce_login':True,'jwt_signature_and_role':True,'code_replay_denied':True,'logout':True,'api_jwt_and_role_verified':True}
print(json.dumps(results,indent=2))
