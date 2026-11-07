const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const ts=require('typescript');
function load(entries){
 const storage=new Map(Object.entries(entries));
 const context={exports:{},process:{env:{}},Date,sessionStorage:{getItem:k=>storage.get(k)??null,removeItem:k=>storage.delete(k)}};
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
