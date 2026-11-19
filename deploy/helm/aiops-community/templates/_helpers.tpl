{{- define "aiops-community.componentLabels" -}}
app.kubernetes.io/name: aiops-community
app.kubernetes.io/instance: {{ .release | quote }}
app.kubernetes.io/component: {{ .component | quote }}
{{- end }}

{{- define "aiops-community.runtimeEnv" -}}
- name: DATABASE_URL
  valueFrom:
    secretKeyRef:
      name: {{ required "runtime.connectionSecret is required" .Values.runtime.connectionSecret | quote }}
      key: DATABASE_URL
- name: REDIS_URL
  valueFrom:
    secretKeyRef:
      name: {{ .Values.runtime.connectionSecret | quote }}
      key: REDIS_URL
- name: OPA_URL
  value: {{ required "runtime.opaUrl is required" .Values.runtime.opaUrl | quote }}
- name: OIDC_ISSUER
  value: {{ required "runtime.oidcIssuer is required" .Values.runtime.oidcIssuer | quote }}
- name: OIDC_JWKS_URL
  value: {{ required "runtime.oidcJwksUrl is required" .Values.runtime.oidcJwksUrl | quote }}
- name: OIDC_CLIENT_ID
  value: {{ .Values.runtime.oidcClientId | quote }}
- name: CORS_ORIGINS
  value: {{ required "runtime.webOrigin is required" .Values.runtime.webOrigin | quote }}
- name: LLM_PROVIDERS
  value: "[]"
- name: K8S_CLUSTERS
  {{- if .Values.reader.enabled }}
  {{- $namespace := required "reader.namespace is required when reader.enabled is true" .Values.reader.namespace }}
  {{- $registry := dict "id" .Values.reader.clusterID "display_name" .Values.reader.clusterID "environment" "production" "server" "https://kubernetes.default.svc" "namespaces" (list $namespace) "subjects" .Values.reader.subjects "ca_file" "/run/aiops/reader/ca.crt" "token_file" "/run/aiops/reader/token" }}
  value: {{ list $registry | toJson | quote }}
  {{- else }}
  value: "[]"
  {{- end }}
{{- end }}

{{- define "aiops-community.containerSecurity" -}}
allowPrivilegeEscalation: false
capabilities:
  drop: ["ALL"]
{{- end }}
