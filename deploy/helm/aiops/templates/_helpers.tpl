{{- define "aiops.labels" -}}
app.kubernetes.io/part-of: aiops
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end }}

{{- /* call with (dict "ctx" $ "name" "aiops-api") */ -}}
{{- define "aiops.meta" -}}
name: {{ .name }}
namespace: {{ .ctx.Release.Namespace }}
labels:
  app.kubernetes.io/name: {{ .name }}
  {{- include "aiops.labels" .ctx | nindent 2 }}
{{- end }}

{{- define "aiops.podSecurity" -}}
runAsNonRoot: true
seccompProfile: {type: RuntimeDefault}
{{- if not .ctx.Values.openshift }}
runAsUser: {{ .uid }}
runAsGroup: {{ .uid }}
fsGroup: {{ .uid }}
{{- end }}
{{- end }}

{{- define "aiops.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities: {drop: [ALL]}
{{- end }}

{{- define "aiops.pullSecrets" -}}
{{- with .Values.images.pullSecret }}
imagePullSecrets: [{name: {{ . }}}]
{{- end }}
{{- end }}

{{- define "aiops.wildcard" -}}
{{- if has "*" .Values.cluster.namespaces }}true{{ end -}}
{{- end }}

{{- define "aiops.registry" -}}
{{- $v := .ctx.Values -}}
{{- $entry := dict "id" $v.cluster.id "display_name" $v.cluster.displayName "environment" $v.cluster.environment
  "server" "https://kubernetes.default.svc" "ca_file" "/run/aiops/ca.crt" "token_file" "/run/aiops/token"
  "namespaces" $v.cluster.namespaces "subjects" (list "*") -}}
{{- if has "*" $v.cluster.namespaces -}}
{{- $_ := set $entry "exclude_namespaces" (concat $v.cluster.excludeNamespaces (list .ctx.Release.Namespace) | uniq) -}}
{{- end -}}
{{- if $v.collector.readNodes }}{{ $_ := set $entry "stats_account" (printf "%s/aiops-node-stats" .ctx.Release.Namespace) }}{{ end -}}
{{- with $v.prometheus.url }}{{ $_ := set $entry "prometheus_url" . }}{{ end -}}
{{- with $v.prometheus.errorRateQuery }}{{ $_ := set $entry "error_rate_query" . }}{{ end -}}
{{- with $v.prometheus.latencyQuery }}{{ $_ := set $entry "latency_query" . }}{{ end -}}
{{- if .writer -}}{{ $_ := set $entry "write_token_file" "/run/aiops/token" }}{{- else if $v.executor.enabled -}}{{ $_ := set $entry "remote_executor" true }}{{- end -}}
{{- list $entry | toJson -}}
{{- end }}

{{- define "aiops.kubeToken" -}}
- name: kube
  projected:
    defaultMode: 0440
    sources:
      - serviceAccountToken: {path: token, expirationSeconds: 3000}
      {{- if .Values.aws.webIdentity }}
      - serviceAccountToken: {path: aws-token, audience: sts.amazonaws.com, expirationSeconds: 3600}
      {{- end }}
      - configMap: {name: kube-root-ca.crt, items: [{key: ca.crt, path: ca.crt}]}
{{- end }}

{{- define "aiops.apiEnv" -}}
envFrom:
  - configMapRef: {name: aiops-config}
  - secretRef: {name: {{ .Values.integrationsSecretName }}, optional: true}
env:
  {{- range $key := list "DATABASE_URL" "LOCAL_AUTH_SECRET" "LOCAL_ADMIN_PASSWORD" }}
  - name: {{ $key }}
    valueFrom: {secretKeyRef: {name: {{ $.Values.secretName }}, key: {{ $key }}}}
  {{- end }}
  # Links in alerts carry the secret part of the address, so they open for whoever receives them.
  - name: PANEL_ENTRY
    valueFrom: {secretKeyRef: {name: {{ .Values.panel.entrySecretName }}, key: PANEL_ENTRY, optional: true}}
{{- end }}
