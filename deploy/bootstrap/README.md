# 单机一键交付（Bootstrap）

## 目标
在单机场景下，用最小维护成本实现可重复交付：生成/校验 env、安装/更新 systemd units/timers、启动关键服务并执行门禁自证。

## 使用
在 Linux 服务器上以 root 执行：

```bash
/opt/quant-sosofl/deploy/bootstrap/bootstrap_linux.sh
```

可选参数：

```bash
/opt/quant-sosofl/deploy/bootstrap/bootstrap_linux.sh \
  --repo /opt/quant-sosofl \
  --env-file /etc/quant-sosofl/env \
  --output-dir /var/lib/quant-sosofl \
  --venv-dir /opt/quant-sosofl/.venv \
  --backup-root /var/backups/quant-sosofl
```

如果脚本没有可执行权限，使用：

```bash
sudo bash /opt/quant-sosofl/deploy/bootstrap/bootstrap_linux.sh
```

不启动服务（只安装/更新）：

```bash
/opt/quant-sosofl/deploy/bootstrap/bootstrap_linux.sh --no-start
```

## 契约
- `OUTPUT_DIR`：运行产物根目录（建议绝对路径，生产建议开启严格模式）。
- `OUTPUT_DIR_STRICT=1`：严格模式，要求 `OUTPUT_DIR` 显式且为绝对路径。
- `LOCK_DIR`：锁文件目录；单机场景建议与 `OUTPUT_DIR` 相同，避免依赖 run 隔离目录导致锁漂移。

## 回滚
脚本在执行前会备份当前 env 与 systemd units/timers；部署或门禁失败时自动停止相关服务并回滚到备份状态。

## 版本追溯
每次执行会生成 `build_info.json` 并同步到 `OUTPUT_DIR/build_info.json`，用于标识线上当前运行版本（支持无 git 环境，通过 content_hash 追溯）。
