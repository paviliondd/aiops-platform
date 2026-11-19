const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const ts=require('typescript');
function load(entries,env={}){
 const storage=new Map(Object.entries(entries));
 const context={exports:{},process:{env:{}},Date,URL,...env,sessionStorage:{getItem:k=>storage.get(k)??null,removeItem:k=>storage.delete(k)}};
 vm.runInNewContext(ts.transpileModule(fs.readFileSync(require.resolve('../lib/auth.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText,context);
 return {api:context.exports,storage};
}
test('anonymous navbar read preserves in-flight PKCE state',()=>{
 const {api,storage}=load({pkce_verifier:'verifier',oidc_state:'state'});
 assert.equal(api.getAccessToken(),null);
 assert.equal(storage.get('pkce_verifier'),'verifier');assert.equal(storage.get('oidc_state'),'state');
});
test('expired access token is removed without canceling new PKCE login',()=>{
 const {api,storage}=load({access_token:'expired',token_exp:'1',pkce_verifier:'new-verifier',oidc_state:'new-state'});
 assert.equal(api.getAccessToken(),null);assert.equal(storage.has('access_token'),false);
 assert.equal(storage.get('pkce_verifier'),'new-verifier');
});
test('valid access token remains available',()=>{
 const {api}=load({access_token:'valid',token_exp:String(Date.now()+60000)});
 assert.equal(api.getAccessToken(),'valid');
});
test('validation errors display a readable message', () => {
 const { api } = load({});
 assert.equal(api.errorText(422, { detail: [{ msg: 'required' }] }), 'HTTP 422: Invalid request data');
});
test('unexpected API error details do not break the error view', () => {
 const { api } = load({});
 assert.equal(api.errorText(403, { detail: { code: 'policy_denied', reasons: 'unexpected' } }), 'HTTP 403 policy_denied');
 assert.equal(api.errorText(403, { detail: { reasons: ['Unavailable', false] } }), 'HTTP 403: Unavailable');
});


test("runtime API URL wins over the image default", async () => {
 let requested;
 const {api}=load({},{
  process:{env:{NEXT_PUBLIC_API_URL:"https://build.example"}},
  window:{aiopsPublicConfig:{apiUrl:"https://running.example/proxy/"}},
  fetch:async (url)=>{requested=url;return {status:200,json:async()=>({})};},
 });
 await api.apiFetch("/api/me");
 assert.equal(requested,"https://running.example/proxy/api/me");
});

test("runtime endpoint changes invalidate an earlier session before sending an API request", async () => {
 let authorization;
 const {api,storage}=load({
  access_token:"old-token",token_exp:String(Date.now()+60000),
  aiops_session_config:JSON.stringify(["https://old.example","http://localhost:8080","aiops","aiops-web"]),
 },{
  window:{aiopsPublicConfig:{apiUrl:"https://new.example"}},
  fetch:async (_,options)=>{authorization=options.headers.Authorization;return {status:200,json:async()=>({})};},
 });
 await api.apiFetch("/api/me");
 assert.equal(authorization,undefined);
 assert.equal(storage.has("access_token"),false);
});

test("invalid runtime API configuration fails before making a request", async () => {
 const {api}=load({},{
  window:{aiopsPublicConfig:{apiUrl:"https://user:password@running.example"}},
  fetch:async ()=>{assert.fail("unexpected request");},
 });
 await assert.rejects(api.apiFetch("/api/me"),/Invalid public endpoint/);
});
