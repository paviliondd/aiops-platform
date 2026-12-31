"use client";

import { isDark } from "../../lib/theme";
import { t } from "../../lib/i18n";
import { useEffect, useRef } from "react";
import { editor } from "monaco-editor/editor/editor.api.js";
import "monaco-editor/languages/definitions/hcl/register.js";
import "monaco-editor/languages/definitions/yaml/register.js";

self.MonacoEnvironment = {
  getWorker: () => new Worker(new URL("monaco-editor/editor/editor.worker.js", import.meta.url)),
};

type Props = {
  filename: string;
  value: string;
  readOnly: boolean;
  onChange: (value: string) => void;
};

export default function DraftEditor({ filename, value, readOnly, onChange }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const instance = useRef<editor.IStandaloneCodeEditor | null>(null);

  useEffect(() => {
    if (!host.current) return;
    const lang = /\.(ya?ml|json)$/.test(filename) ? "yaml" : filename.endsWith(".tf") ? "hcl" : "plaintext";
    const model = editor.createModel("", lang);
    const view = editor.create(host.current, {
      model,
      automaticLayout: true,
      ariaLabel: filename,
      readOnly,
      minimap: { enabled: false },
      theme: isDark() ? "vs-dark" : "vs",
      scrollBeyondLastLine: false,
      tabSize: 2,
    });
    instance.current = view;
    return () => {
      instance.current = null;
      view.dispose();
      model.dispose();
    };
  }, [filename, readOnly]);

  useEffect(() => {
    const model = instance.current?.getModel();
    if (model && model.getValue() !== value) model.setValue(value);
  }, [filename, readOnly, value]);

  useEffect(() => {
    const subscription = instance.current?.onDidChangeModelContent(() => {
      const next = instance.current?.getValue();
      if (!readOnly && next !== undefined && next !== value) onChange(next);
    });
    return () => subscription?.dispose();
  }, [filename, onChange, readOnly, value]);

  return <div ref={host} className="iac-editor" />;
}
