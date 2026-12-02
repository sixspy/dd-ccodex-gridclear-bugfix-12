# 电力现货出清台（22-gridclear）

- **所属领域**：其它垂类行业  
- **子方向**：电力现货市场出清与结算  
- **端口**：`12540:8000`（`docker compose up -d --build`）

## 骨架一句话

交易日申报截止后须先封存边际出清快照，才能回写正式结算电量；未封存出清快照则正式结算电量零增；阻塞管理锁定后才能入账偏差考核。

## H3 备择写路径

| 链路 | 路径甲 | 路径乙 |
| --- | --- | --- |
| 出清快照→结算 | 未封存整笔拒写正式结算 | 影子结算草案待封存后原子升正 |
| 阻塞锁→偏差考核 | 缺阻塞锁整笔拒写考核 | 影子考核草案 |
| 闸门→出清演算 | 未关闸禁跑正式出清 | 试算出清不落正式封存链 |

## 超时世代互斥（BUGFIX-12）

键「超时世代互斥」是逐交割时段的争用锁。落库采**甲写法**：

- 持锁世代号与正式考核写入同事务（`BEGIN IMMEDIATE`），世代失配整笔回滚，正式考核无新行；
- 锁超时后世代号立即失效，旧会话/旧持有人的写权当场作废，超时窗口不可复用；
- 阻塞锁页显示的是锁的**真实状态**（有效 / 已超时·作废），不会把超时旧主人展示为有效；
- 乙写法的影子争用匣不作为第二写口：草案可存在，但永不落成正式考核行。

| 路由 | 说明 |
| --- | --- |
| `POST /api/locks/acquire` | 抢锁或接管超时锁，返回新 `generation` |
| `POST /api/locks/renew` | 仅有效世代可续持 |
| `POST /api/locks/release` | 旧会话/超时旧主人释放被拒 |
| `GET /api/locks/mutex` | 按交割时段读取互斥状态 |
| `POST /api/imbalance/assess_formal` | 正式写口，须携带 `lock_key` 与 `lock_generation` |

回归测试：`tests/gc_b12_lock_ttl.py`、`tests/gc_b12_mirage_ttl.py`、`tests/gc_b12_race_ttl.py`，以及并发对打脚本 `tests/race_gc_b12_ttl.py`（12 轮 × 10 路，超过 110 次并发争用）。

## 账号

| 用户名 | 密码 | 角色 |
| --- | --- | --- |
| dispatcher | grid123 | 出清调度 |
| trader | bid123 | 申报员 |
| viewer | view123 | 只读 |

## 一键起栈

```bash
cd projects/22-gridclear
docker compose up -d --build
# 浏览器 http://127.0.0.1:12537
```

## 本地开发

```bash
cd projects/22-gridclear
pip install -r requirements.txt
python -m uvicorn app:app --app-dir backend --reload --port 8000
pytest
python scripts/count_loc.py
```

## 业务模块（后端）

`clearing_engine` · `gates_svc` · `clearing_svc` · `snapshots_svc` · `settlements_svc` · `congestion_svc` · `imbalance_svc` · `market_svc` · `audit_svc` · `locks_svc` · `stubs_scada` · `stubs_cim`

## 前端视图

出清看板 · 申报曲线 · 结算流水 · 阻塞锁 · 偏差考核 · 交易日历 · 机组 · 主体 · 空桩桥 · 操作审计