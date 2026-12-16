import { useState } from "react";
import { api, type ProviderStatus } from "./api";

export function ProviderSettings({
  config,
  onChange,
}: {
  config: ProviderStatus | undefined;
  onChange: (config: ProviderStatus) => void;
}) {
  const [address, setAddress] = useState(config?.base_url || "");
  const [model, setModel] = useState(config?.model || "");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string }>();
  const unchanged =
    address.trim() === config?.base_url &&
    model.trim() === config.model &&
    !key;
  const keepKey =
    config?.source === "workbench" &&
    config.has_key &&
    address.trim() === config.base_url;

  async function perform(operation: () => Promise<string>) {
    setBusy(true);
    setResult(undefined);
    try {
      setResult({ ok: true, text: await operation() });
    } catch (error) {
      setResult({
        ok: false,
        text: error instanceof Error ? error.message : "API 配置操作失败。",
      });
    } finally {
      setBusy(false);
    }
  }

  function apply(saved: ProviderStatus) {
    setAddress(saved.base_url);
    setModel(saved.model);
    setKey("");
    onChange(saved);
  }

  return (
    <form
      className="provider-settings"
      onSubmit={(event) => {
        event.preventDefault();
        void perform(async () => {
          apply(
            await api<ProviderStatus>("/settings/provider", "PUT", {
              base_url: address.trim(),
              model: model.trim(),
              api_key: key.trim() || null,
            }),
          );
          return "API 配置已保存，可在创作助手选择兼容 API。";
        });
      }}
    >
      <label>
        API 基础地址
        <input
          value={address}
          onChange={(event) => setAddress(event.target.value)}
          placeholder="https://api.openai.com/v1"
          required
        />
      </label>
      <label>
        默认模型名
        <input
          value={model}
          onChange={(event) => setModel(event.target.value)}
          placeholder="填写服务商提供的模型 ID"
          required
        />
      </label>
      <label>
        API Key
        <input
          type="password"
          autoComplete="off"
          value={key}
          onChange={(event) => setKey(event.target.value)}
          placeholder={
            keepKey
              ? "已保存，留空保留"
              : "填写 Key（无需认证的本机 API 可留空）"
          }
        />
      </label>
      <p className="muted">
        Key
        保存在本机后端配置。连接测试会发送一条简短测试消息，且可能产生模型用量。
      </p>
      <div className="button-row">
        <button
          className="primary"
          type="submit"
          disabled={busy || !address.trim() || !model.trim()}
        >
          保存 API 配置
        </button>
        <button
          className="secondary"
          type="button"
          disabled={busy || !config?.configured || !unchanged}
          onClick={() =>
            void perform(async () => {
              const response = await api<{ ok: boolean; model: string }>(
                "/settings/provider/test",
                "POST",
              );
              return `连接成功，模型 ${response.model} 已响应。`;
            })
          }
        >
          测试连接
        </button>
        {(config?.source === "workbench" ||
          config?.source === "unreadable") && (
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void perform(async () => {
                apply(
                  await api<ProviderStatus>("/settings/provider", "DELETE"),
                );
                return "已清除界面保存的配置，恢复使用启动环境。";
              })
            }
          >
            清除本机配置
          </button>
        )}
      </div>
      {result && (
        <p
          className={result.ok ? "muted" : "danger-text"}
          role={result.ok ? "status" : "alert"}
        >
          {result.text}
        </p>
      )}
    </form>
  );
}
