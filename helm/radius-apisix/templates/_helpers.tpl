{{- define "radius-apisix.namespace" -}}
{{- .Values.namespace | default .Release.Namespace -}}
{{- end }}

{{- define "radius-apisix.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "radius-apisix.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}

{{- define "radius-apisix.imagePullSecrets" -}}
{{- with .Values.global.imagePullSecrets }}
{{- if gt (len .) 0 }}
imagePullSecrets:
{{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}
{{- end }}

{{- define "radius-apisix.apisixDnsPolicy" -}}
{{- if .Values.apisix.dnsPolicy }}{{ .Values.apisix.dnsPolicy }}{{- else if .Values.apisix.hostNetwork }}ClusterFirstWithHostNet{{- else }}ClusterFirst{{- end }}
{{- end }}

{{- define "radius-apisix.kafkaBroker" -}}
{{- printf "%s.%s.svc.cluster.local:%d" .Values.kafka.service.name (include "radius-apisix.namespace" .) (.Values.kafka.service.port | int) -}}
{{- end }}

{{- define "radius-apisix.postgresHost" -}}
{{- printf "%s.%s.svc.cluster.local" .Values.postgres.service.name (include "radius-apisix.namespace" .) -}}
{{- end }}

{{- define "radius-apisix.postgresDSN" -}}
{{- $p := .Values.postgres -}}
{{- printf "host=%s port=%d user=%s password=%s dbname=%s sslmode=disable" (include "radius-apisix.postgresHost" .) ($p.service.port | int) $p.auth.username $p.auth.password $p.auth.database -}}
{{- end }}

{{- define "radius-apisix.freeradiusBackendImage" -}}
{{- if .Values.kafka.enabled -}}
{{- printf "%s:%s" .Values.freeradius.kafkaImage.repository .Values.freeradius.kafkaImage.tag -}}
{{- else -}}
{{- printf "%s:%s" .Values.freeradius.image.repository .Values.freeradius.image.tag -}}
{{- end -}}
{{- end }}

{{- define "radius-apisix.aaaServerImage" -}}
{{- if .Values.kafka.enabled -}}
{{- printf "%s:%s" .Values.freeradius.kafkaImage.repository .Values.freeradius.kafkaImage.tag -}}
{{- else -}}
{{- printf "%s:%s" .Values.freeradius.image.repository .Values.freeradius.image.tag -}}
{{- end -}}
{{- end }}

{{- define "radius-apisix.enterpriseMaskingEnv" -}}
{{- $m := .Values.kafka.enterpriseMasking -}}
- name: MASK_ENABLED
  value: {{ $m.enabled | quote }}
- name: MASK_USERNAME_ENABLED
  value: {{ $m.userName.enabled | quote }}
- name: MASK_USERNAME_REPLACEMENT
  value: {{ $m.userName.replacement | quote }}
- name: MASK_CALLING_STATION_ENABLED
  value: {{ $m.callingStationId.enabled | quote }}
- name: MASK_CALLING_STATION_REPLACEMENT
  value: {{ $m.callingStationId.replacement | quote }}
- name: MASK_NAS_IP_ENABLED
  value: {{ $m.nasIpAddress.enabled | quote }}
- name: MASK_NAS_IP_REPLACEMENT
  value: {{ $m.nasIpAddress.replacement | quote }}
- name: MASK_NAS_IPV6_ENABLED
  value: {{ $m.nasIpv6Address.enabled | quote }}
- name: MASK_NAS_IPV6_REPLACEMENT
  value: {{ $m.nasIpv6Address.replacement | quote }}
- name: MASK_FRAMED_IP_ENABLED
  value: {{ $m.framedIpAddress.enabled | quote }}
- name: MASK_FRAMED_IP_REPLACEMENT
  value: {{ $m.framedIpAddress.replacement | quote }}
{{- end }}
