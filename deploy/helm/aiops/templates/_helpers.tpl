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

{{- /* call with (dict "ctx" $ "part" "api") */ -}}
{{- define "aiops.image" -}}
{{- get .ctx.Values.images .part | default (printf "ghcr.io/paviliondd/aiops-platform/aiops-%s:%s" .part .ctx.Chart.AppVersion) -}}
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
  # Optional. A key of its own for stored connections and Terraform state; without it LOCAL_AUTH_SECRET protects them.
  - name: CONNECTIONS_KEY
    valueFrom: {secretKeyRef: {name: {{ .Values.secretName }}, key: CONNECTIONS_KEY, optional: true}}
  # Links in alerts carry the secret part of the address, so they open for whoever receives them.
  - name: PANEL_ENTRY
    valueFrom: {secretKeyRef: {name: {{ .Values.panel.entrySecretName }}, key: PANEL_ENTRY, optional: true}}
{{- end }}

{{- /* The spec of a Job that makes one backup. */ -}}
{{- define "aiops.backupJob" -}}
backoffLimit: 1
activeDeadlineSeconds: 1800
ttlSecondsAfterFinished: 604800 # also cleans up after ./install.sh backup
template:
  metadata:
    labels:
      app.kubernetes.io/name: aiops-backup
      {{- include "aiops.labels" . | nindent 6 }}
  spec:
    restartPolicy: Never
    automountServiceAccountToken: false
    {{- include "aiops.pullSecrets" . | nindent 4 }}
    securityContext: {{- include "aiops.podSecurity" (dict "ctx" $ "uid" 999) | nindent 6 }}
    containers:
      - name: backup
        image: {{ .Values.images.postgres }}
        imagePullPolicy: {{ .Values.images.pullPolicy }}
        command: [bash, -ceu]
        args:
          - |
            set -o pipefail
            # Networks that enforce policies let a new pod in only after a few seconds.
            for _ in $(seq 60); do pg_isready -q -h aiops-postgres && break; sleep 1; done
            file=/backup/aiops-$(date -u +%Y%m%dT%H%M%SZ).dump
            pg_dump -h aiops-postgres -U aiops -d aiops -Fc -f "$file.part"
            # A dump that cannot be listed cannot be restored.
            test "$(pg_restore --list "$file.part" | grep -c 'TABLE DATA')" -ge 5
            mv "$file.part" "$file"
            ls -1t /backup/aiops-*.dump | tail -n +{{ add1 .Values.backup.keep }} | xargs -r rm --
            ls -lh "$file"
            # The API reads this line and says so when no new one arrives. The backup is good either way.
            psql -h aiops-postgres -U aiops -d aiops -qc "INSERT INTO collector_status (id, at, document) VALUES ('backup', now(), jsonb_build_object('every_seconds', {{ mul .Values.backup.maxAgeHours 1200 }}, 'bytes', $(stat -c %s "$file"), 'kept', $(ls -1 /backup/aiops-*.dump | wc -l))) ON CONFLICT (id) DO UPDATE SET at=EXCLUDED.at, document=EXCLUDED.document" || echo "the backup is good, but its time was not recorded"
        env:
          - name: PGPASSWORD
            valueFrom: {secretKeyRef: {name: {{ .Values.secretName }}, key: POSTGRES_PASSWORD}}
        securityContext: {{- include "aiops.containerSecurity" . | nindent 10 }}
        resources: {requests: {cpu: 50m, memory: 64Mi}, limits: {memory: 256Mi}}
        volumeMounts: [{name: backup, mountPath: /backup}, {name: tmp, mountPath: /tmp}]
    volumes:
      - {name: backup, persistentVolumeClaim: {claimName: aiops-backup}}
      - {name: tmp, emptyDir: {}}
{{- end }}
