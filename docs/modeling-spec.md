# DeFiPool 建模规范

- 规范版本：`1.0.0`
- 对应证据基线：`DeFiPool_Revised_20261127.spfx`（Simio 21.298.57236.0）
- 状态：现行唯一真相（single source of truth）
- 适用范围：Python（salabim）实现与 Simio 修订版实现的共同业务语义

## 0. 规范的地位

本规范是实现中立的《DeFiPool 建模规范》，是 Python 与 Simio 两套实现的**唯一真相**。参数、分布、事件顺序、交易/套利/LP 公式、指标定义、方案网格、极端值场景和统计验收规则以本文件为准；实现代码、结果 CSV、幻灯片口径都必须回溯到本文件。

本规范**不规定**以下内容：

- 随机数生成器的种类、种子、抽样调用顺序（共同日历除外，见 §5.2）；
- 浮点运算顺序、中间变量类型、求和顺序；
- 类名、组件名、文件组织、内部数据结构；
- 满足既定不变量的具体大单再分配方案。

两套实现只要在规定的容差内统计等价，即视为同一模型的两个实现（见 §8）。

## 1. 实体与状态

### 1.1 流动性池

单一恒定乘积流动性池，双边代币 Token A 与 Token B。池由 LP 注入双边资产，按恒定乘积规则为交易者提供兑换服务。

### 1.2 储备

池内当前持有的 Token A 余额 `x` 与 Token B 余额 `y`，是交易、套利与撤资共同消耗的资源。储备不能为负；储备归零后无法继续报价。

### 1.3 池内价格

池内即时报价 `q = y / x`，单位为枚 B / 枚 A，由储备比例实时决定。`x = 0` 时池内价格无定义（按储备不可用处理）。

### 1.4 外部参照价格

外部市场的 Token A 价格 `p`（枚 B / 枚 A），按小时随机游走。`p` 是套利触发、无常损失、持币基准和所有 B 计价估值的基准。

### 1.5 LP 份额

LP 对池内资产的按比例索取权，初始为 `s = 100`。添加/移除指令按比例增减份额。系统始终保留至少 1 份，供固定份额对照投资者使用。

### 1.6 交易订单

一次代币兑换请求，携带：

- **交易类型**（档位）`Class`：1 = 小额，2 = 中额，3 = 大额；
- **交易方向** `Direction`：1 = A→B（输入 A、输出 B），2 = B→A（输入 B、输出 A）；
- **交易规模** `Amount`：以 Token A 计的名义规模 `a`；
- **滑点容忍度**：所有档位统一为 3%（`0.03`）。

B→A 订单的实际输入量按池内价格折算为 `u = a * q`。

### 1.7 交易类型

三档订单的分布与规模区间：

| Class | 名称 | 概率 | 规模区间（枚 A，含端点） |
| --- | --- | ---: | --- |
| 1 | 小额 | 60% | [100, 1,000] |
| 2 | 中额 | 30% | [1,000, 10,000] |
| 3 | 大额 | 10% | [10,000, 50,000] |

规模取区间内的整数。修订版**不再按档位区分滑点容忍度**，统一为 3%。

### 1.8 套利者

每个整点观察外部参照价格与池内报价。当价差收益在扣除池内手续费后**严格大于 25 B** 时，最多执行一笔最优套利单。套利者的 25 B 是外部固定成本，不从池内储备扣除。

### 1.9 固定 1 份对照投资者

从初始 100 份 LP 份额中持有 1 份，期间不添加、不撤出，持有到期末的参照投资者。其初始资产相当于 10,000 A + 20,000 B（初始价值 40,000 B）。期末与原币持币基准在同一外部价格下比较。

### 1.10 持币基准

将固定 1 份对照投资者的初始两种代币一直持有到期末的价值。期末与池中 1 份份额价值使用**同一时点、同一外部价格**计价。

### 1.11 无常损失

理想无手续费、池内价与外部价对齐时，初始恒定乘积头寸相对**标准 A/B 持币基准**的价值差。修订版以初始组合的持币价值为基准，同时报告金额 `LossB` 与比例 `TheoryIL`。

### 1.12 池级损益

期末池价值扣除期初池价值与期间净存入后的余额，包含外部价格重估和留在池内的手续费，以 Token B 计。它描述整个池子的损益，不是单个 LP 的收益率。

## 2. 输入分布与参数

### 2.1 时间与初值

| 项目 | 设定 |
| --- | --- |
| 时间单位 | 小时 |
| 仿真长度 | 168 小时，**包含第 168 小时的事件**，无预热 |
| 初始 A 储备 `x0` | 1,000,000 |
| 初始 B 储备 `y0` | 2,000,000 |
| 初始份额 `s0` | 100 |
| 初始外部价格 `p0` | 2.0 B/A |
| 初始池价值 | 4,000,000 B |
| 固定份额对照初始资产 | 1/100 份额 = 10,000 A + 20,000 B = 40,000 B |
| 小时快照 | t = 0, 1, …, 168，共 **169** 条 |
| 处理时长 | 交易、套利、LP 添加/移除、记录均为 **0**；无等待队列 |

### 2.2 到达过程

| 事件源 | 分布 | 参数 |
| --- | --- | --- |
| 普通订单 | 泊松过程（指数间隔） | 均值 5 分钟，即到达率 12 笔/小时 |
| LP 添加 | 泊松过程（指数间隔） | 均值 2 小时，即到达率 0.5 次/小时 |
| LP 移除 | 泊松过程（指数间隔） | 均值 3 小时，即到达率 1/3 次/小时 |
| 市场时钟 | 确定性 | 每 1 小时一次 |

普通订单方向各 50%。LP 添加规模取 [10,000, 100,000] 枚 A 的整数；LP 移除规模取 [10,000, 50,000] 枚 A 的整数；两者按事件时刻的池内比例配套 Token B。

### 2.3 外部价格路径

低波动路径：

```text
p_0 = 2.0
p_t = max(1e-9, p_{t-1} * (1 + eps_t)),  t = 1..168
eps_t ~ Normal(0, sigma),  sigma = 0.02
```

高波动方案使用**同一日历的同一条标准化冲击**，幅度放大 2.5 倍并沿高波动路径自身递推：

```text
h_0 = 2.0
h_t = max(1e-9, h_{t-1} * (1 + 2.5 * eps_t)),  t = 1..168
```

等价写法（逐小时冲击口径）：`h_t / h_{t-1} - 1 = 2.5 * (p_t / p_{t-1} - 1)`。规范只要求逐小时冲击关系成立，不规定冲击的抽样实现。

### 2.4 费率与容忍度

| 参数 | 取值 |
| --- | --- |
| 手续费率 `f` | 0.003（S1–S4）或 0.005（S5–S8），每笔成交按输入量收取并留在池内 |
| 普通订单滑点容忍度 | **统一 3%**；滑点等于 0.03 时允许成交，严格大于 0.03 时拒绝 |
| 套利固定成本 | 25 B |
| 套利频率 | 每小时最多一笔；t = 0 不套利 |
| 套利执行条件 | 扣除池内手续费后的收益**严格大于** 25 B |

### 2.5 日历

输入分为四张表，共用列 `Time, RunID, Class, Direction, Amount, Price`；修订版交易表另含 `HighMixClass, HighMixAmount`，市场表另含 `HighVolPrice`。

| 表 | 时间范围 | 语义 |
| --- | --- | --- |
| TradeInputs | [0, 168] | 普通订单到达；`Amount` 为名义 A 规模 |
| AddInputs | [0, 168] | LP 添加到达；`Amount` 为 A 规模 |
| RemoveInputs | [0, 168] | LP 移除到达；`Amount` 为 A 规模 |
| MarketInputs | [0, 168] | 市场时点；含 t=0 与 t=168，共 169 行/日历；`Price` 与 `HighVolPrice` |

`RunID` 是日历标签，不是 Simio 随机数种子。正式日历的种子标签为 20261026–20261055（30 个），映射 RunID 1–10、12–31（跳过历史边界日历 11）。

## 3. 事件顺序

同一时刻按固定优先级处理：

1. **市场更新**：更新外部价格 → 检查并执行至多一笔套利 → 记录小时快照；
2. **LP 操作**：LP 添加 / 移除；
3. **普通交易**：报价、滑点判定、成交或拒绝。

处理时长为 0，不形成等待队列。正式日历中同一日历内不存在同刻事件；自定义日历若出现同刻事件，必须按上述顺序确定性处理。同属一个优先级的多条事件按日历中的行序处理。

t = 0 时只初始化状态并记录初始快照，不执行套利。t = 1..168 的每个整点执行市场更新。处理完 t = 168 的所有事件后计算期末指标。

## 4. 交易、套利与 LP 公式

以下公式中 `x, y, s, p, q` 均取事件发生前的当前值；`f` 为方案费率；储备增量以流入池为正、流出为负。公式表达数学语义，实现可自行选择等价的浮点运算顺序。

### 4.1 普通订单

1. 增加 `Arrivals`、对应档位 `Count`、`OrderDemandA += a`；A→B 另加 `AtoBOrders` 与 `OrderDemandAtoB += a`。
2. 若 `x <= 0` 或 `y <= 0`：增加 `StockReject` 与对应档 `Failures`，订单结束，储备不变。
3. 计算池内价格 `q = y / x` 与报价：

| 方向 | 输入量 `u` | `rin, rout` | 滑点 |
| --- | --- | --- | --- |
| A→B | `u = a` | `rin = x, rout = y` | `1 - (out / u) / q` |
| B→A | `u = a * q` | `rin = y, rout = x` | `(u / out) / q - 1` |

```text
e   = (1 - f) * u
out = rout * e / (rin + e)
```

4. 把滑点计入对应档的报价次数与滑点总和，**包括随后被滑点拒绝的报价**。若滑点严格大于 0.03，增加 `SlipReject` 与对应档 `Failures`，储备不变。
5. 成交时：
   - A→B：`dA = u`，`dB = -out`；
   - B→A：`dA = -out`，`dB = u`。
   含费的整个 `u` 进入储备。增加 `Success`、`VolumeA += a`（B→A 也记录名义 A 规模），并执行 §4.3 的资金账。

普通成交另更新历史兼容指标 `FeeB += f * u * (q if A→B else 1)`，其中 `q` 取成交前池内价。

### 4.2 市场更新与套利

外部价格变动前先记价格重估，再更新价格：

```text
PriceRevaluationB += x * (p_new - p)
p = p_new
```

套利在更新后的外部价格下检查，只在套利开启、`t > 0`、`x > 0`、`y > 0` 时考虑。令 `g = max(1 - f, 1e-12)`，检验期间使用交易前储备。

| 条件 | 方向 | 最优原始输入量 `u` |
| --- | --- | --- |
| `g * y > p * x` | A→B | `max(0, (sqrt(g * x * y / p) - x) / g)` |
| `g * p * x > y` | B→A | `max(0, (sqrt(g * x * y * p) - y) / g)` |
| 其他 | 无 | 0 |

用 `e = g * u` 与同一恒定乘积报价公式计算 `out`。套利者收益：

- A→B：`profit = out - p * u`；
- B→A：`profit = p * out - u`。

仅当 `profit > 25` **严格成立**时执行，最多一笔/小时，使用与普通成交相同的储备增量方向和资金账，但不应用普通订单的滑点阈值。成交后：

```text
ArbTrades += 1
ArbNetProfitB += profit - 25
ArbGapNarrowed += 1   # 若成交后 |q - p| 严格小于成交前；最优报价下每次执行均满足
```

25 B 固定成本不扣减池内储备。套利不增加 `Arrivals, Success, VolumeA, FeeB` 与按档滑点计数。

### 4.3 每笔成交的资金账

```text
fee_a = f * u (A→B) 或 0 (B→A)
fee_b = 0 (A→B) 或 f * u (B→A)
fee_market_b = p * fee_a + fee_b          # p 为成交时外部价

SwapNetA += dA
SwapNetB += dB
FeeTokenA += fee_a
FeeTokenB += fee_b
SwapNonFeeValueB += p * (dA - fee_a) + (dB - fee_b)

CustomerFeeMarketB += fee_market_b        # 普通成交
ArbFeeMarketB     += fee_market_b         # 套利成交

x += dA
y += dB
```

`FeeB`（历史指标）与 `MarketFeeB`（修订版分项）口径不同：前者只统计普通交易、A 币费用按成交前池内价折算；后者统计普通与套利、统一按成交时外部价折算。

### 4.4 LP 添加

仅在 `x > 0, y > 0, s > 0` 时执行，使用添加前的 `x, y, s`：

```text
q = y / x
接受量 a
注入 a 枚 A 与 a * q 枚 B
s += s * a / x
LpInA += a
LpInB += a * q
LpInValueB += p * a + a * q       # p 为当时外部价
x += a
y += a * q
LPAdds += 1
```

否则仅增加 `LPSkipped`。

### 4.5 LP 移除

仅在 `x > 0, y > 0, s > 1` 时执行：

```text
r = min(a / x, max(0, 1 - 1 / s))
实际取出 A = x * r
实际取出 B = y * r
s = max(1, s - s * r)
LpOutA += x * r
LpOutB += y * r
LpOutValueB += p * x * r + y * r
x -= x * r
y -= y * r
LPRemoves += 1
```

不满足条件时实际取出为零并增加 `LPSkipped`。**每次**移除请求均记录：

```text
LPShortfall += max(0, a - 实际取出 A)
```

任何情况下都保留至少 1 份份额，使固定 1 份对照投资者始终存在。

## 5. 方案网格与日历集

### 5.1 2×2×2 方案网格

| 方案 | 费率 `fee` | 波动率 `sigma` | 大单档 `mix_level` | 套利 |
| --- | ---: | ---: | ---: | --- |
| S1 | 0.003 | 0.02 | 0 | 开 |
| S2 | 0.003 | 0.02 | 1 | 开 |
| S3 | 0.003 | 0.05 | 0 | 开 |
| S4 | 0.003 | 0.05 | 1 | 开 |
| S5 | 0.005 | 0.02 | 0 | 开 |
| S6 | 0.005 | 0.02 | 1 | 开 |
| S7 | 0.005 | 0.05 | 0 | 开 |
| S8 | 0.005 | 0.05 | 1 | 开 |
| ArbOffS1 | 0.003 | 0.02 | 0 | 关 |
| ArbOffS3 | 0.003 | 0.05 | 0 | 关 |

- 费率：0.3% / 0.5%；
- 外部小时波动率：2% / 5%；
- 大单占比：基准约 10% / 高清约 20%；
- `ArbOffS1`、`ArbOffS3` 是与 S1、S3 配对的关闭套利对照，必须扩展到与正式方案相同的 30 份日历。

### 5.2 共同日历集与独立复制

**共同日历集（common）**：

- 30 份预生成日历，标签 20261026–20261055，`RunID` 为 1–10、12–31；
- Python 与 Simio 读取**同一份**四张表（运行包内字节一致），逐日历配对；
- 用于主门槛配对检验（§8.1）。

**独立复制（independent）**：

- 从同一规范分布独立抽取、与共同集不相交的另一组 30 份日历；
- Python 与 Simio 各自使用自己的独立抽样（允许不同随机数生成器与不同 seed base），`RunID` 1–30，manifest 必须注明 `calendar_mode = independent` 与 `seed_semantics = calendar label`；
- 用于非配对 Welch 复核（§8.2），不作为主门槛。

规范不固定共同日历的抽样调用顺序；共同日历一旦生成，就作为冻结的输入工件由两套实现共同读取。独立复制只要求满足 §2 的分布与不变量。

### 5.3 高波动路径

高波动方案读取同一日历的 `HighVolPrice` 列。该列必须满足 §2.3 的逐小时冲击关系：高波动冲击 = 2.5 × 同日历低波动冲击。低波动与高波动路径在 t=0 均为 2.0。

### 5.4 高大单守恒

高清大单方案（`mix_level = 1`）对每个日历、**每个方向分别**满足：

- 订单笔数不变：`N_high = N_base`；
- 名义 A 总量不变：`Σ Amount_high = Σ Amount_base`；
- 大单笔数 = `round(0.20 * N_base)`；
- 被晋升的大单（`HighMixClass = 3`）规模落在 [10,000, 14,000] 枚 A；
- 所有订单的 `HighMixAmount` 落在其 `HighMixClass` 对应的规模区间内；
- 时间、方向、`RunID` 不变。

具体的晋升对象与让量分摊由实现决定，但必须同时满足以上不变量。共同日历的 `HighMixClass / HighMixAmount` 已预先生成，两套实现读取同一值；独立日历由各实现自行生成合法值。

### 5.5 内嵌输入表的证据事实

修订版 Simio 模型内嵌输入表，**仓库 `simio/inputs/*.csv` 只覆盖旧基准子集，不是修订版的运行输入**。归档模型的 31 个日历（含历史边界 RunID 11）行数为：TradeInputs 60,506；AddInputs 2,523；RemoveInputs 1,698；MarketInputs 5,239。正式验收只使用其中的 30 个正式日历。

## 6. 指标与快照

### 6.1 逐次宽表控制列

Python 与 Simio 共用 7 个控制列：

`scenario, seed, input_id, fee, sigma, mix_level, arbitrage_enabled`

`seed` 是日历标签；`input_id` 是 `RunID`。

### 6.2 67 项响应指标

下标顺序与 `simio/results/revised/Simio逐次运行结果.csv` 的列顺序一致。每项指标的定义如下表；数值均为期末值或全周累计值。

| 指标 | 定义 |
| --- | --- |
| `Arrivals` | 普通订单到达笔数（不含套利）。 |
| `Success` | 普通订单成交笔数。 |
| `SlipReject` | 因滑点严格超过 3% 而放弃的普通订单笔数。 |
| `StockReject` | 因 `x <= 0` 或 `y <= 0` 而放弃的普通订单笔数。 |
| `VolumeA` | 普通成交订单的名义 A 规模之和（B→A 按名义 A 计）。 |
| `FeeB` | 历史兼容手续费：普通成交的 `f * u * (成交前 q if A→B else 1)` 之和。 |
| `LPAdds` | 成功执行的 LP 添加次数。 |
| `LPRemoves` | 成功执行的 LP 移除次数。 |
| `LPShortfall` | 所有移除请求的 `max(0, 请求 A - 实际取出 A)` 之和。 |
| `LPSkipped` | 因状态条件不满足而跳过的 LP 添加/移除请求数。 |
| `ReserveA` | 期末 A 储备 `x`。 |
| `ReserveB` | 期末 B 储备 `y`。 |
| `Shares` | 期末 LP 份额 `s`。 |
| `ExternalPrice` | 期末外部参照价格 `p`。 |
| `PoolPrice` | 期末池内价格 `y / x`。 |
| `TheoryIL` | 理想无常损失比例 `LossB / HoldInitialB`（0.01 表示 1%）。 |
| `LossB` | 理想无常损失金额 `max(0, HoldInitialB - IdealPoolB)`。 |
| `LPNetIncomeB` | 池级损益 `PoolValueB - 4,000,000 - LpInValueB + LpOutValueB`。 |
| `PoolValueB` | 期末池价值 `p * x + y`。 |
| `SmallCount` | 小额订单到达笔数。 |
| `SmallAvgSlip` | 小额订单的平均滑点 `SlipSumSmall / max(SmallQuoted, 1)`。 |
| `SmallFailures` | 小额订单的 `SlipReject + StockReject` 笔数。 |
| `MediumCount` | 中额订单到达笔数。 |
| `MediumAvgSlip` | 中额订单的平均滑点 `SlipSumMedium / max(MediumQuoted, 1)`。 |
| `MediumFailures` | 中额订单的 `SlipReject + StockReject` 笔数。 |
| `LargeCount` | 大额订单到达笔数。 |
| `LargeAvgSlip` | 大额订单的平均滑点 `SlipSumLarge / max(LargeQuoted, 1)`。 |
| `LargeFailures` | 大额订单的 `SlipReject + StockReject` 笔数。 |
| `RecordedEvents` | `Snapshots + Arrivals + LPAdds + LPRemoves + LPSkipped`。 |
| `Snapshots` | 小时快照条数，固定为 169。 |
| `CompletedEvents` | 已处理事件总数，恒等于 `RecordedEvents`。 |
| `FilledPath` | 成交路径计数，恒等于 `Success`。 |
| `ReserveFailurePath` | 储备失败路径计数，恒等于 `StockReject`。 |
| `SlippageFailurePath` | 滑点失败路径计数，恒等于 `SlipReject`。 |
| `QueueMean` | 平均等待队列长度，固定为 0。 |
| `RejectPct` | `100 * (SlipReject + StockReject) / max(Arrivals, 1)`。 |
| `OrderDemandA` | 普通订单到达的名义 A 总量。 |
| `OrderDemandAtoB` | A→B 订单到达的名义 A 总量。 |
| `AtoBOrders` | A→B 订单到达笔数。 |
| `SwapNetA` | 普通成交与套利的 A 储备净变动之和（流入为正）。 |
| `SwapNetB` | 普通成交与套利的 B 储备净变动之和（流入为正）。 |
| `FeeTokenA` | 留在池内的 A 手续费之和。 |
| `FeeTokenB` | 留在池内的 B 手续费之和。 |
| `LpInA` | LP 添加注入的 A 总量。 |
| `LpInB` | LP 添加注入的 B 总量。 |
| `LpOutA` | LP 移除取出的 A 总量。 |
| `LpOutB` | LP 移除取出的 B 总量。 |
| `LpInValueB` | LP 添加在添加时外部价下的 B 价值之和 `p * a + a * q`。 |
| `LpOutValueB` | LP 移除在移除时外部价下的 B 价值之和 `p * Aout + Bout`。 |
| `PriceRevaluationB` | 外部价格变动引起的重估 `Σ x_prev * (p_new - p_prev)`。 |
| `SwapNonFeeValueB` | 成交净变动中剔除手续费后的 B 价值 `Σ [p * (dA - fee_a) + (dB - fee_b)]`。 |
| `ArbTrades` | 实际执行的套利笔数。 |
| `ArbNetProfitB` | `Σ (profit - 25)`。 |
| `ArbGapNarrowed` | 成交后 `|q - p|` 严格缩小的套利笔数（最优报价下等于 `ArbTrades`）。 |
| `ArbFeeMarketB` | 套利成交留下的手续费，按成交时外部价折算为 B。 |
| `CustomerFeeMarketB` | 普通成交留下的手续费，按成交时外部价折算为 B。 |
| `MarketFeeB` | `CustomerFeeMarketB + ArbFeeMarketB`。 |
| `HoldInitialB` | 初始组合的期末持币价值 `p * 1,000,000 + 2,000,000`。 |
| `IdealPoolB` | 理想无费、池价对齐外部价时的池价值 `2 * sqrt(1,000,000 * 2,000,000 * p)`。 |
| `PassiveShareB` | 固定 1 份份额的期末价值 `PoolValueB / max(Shares, 1)`。 |
| `PassiveHoldB` | 同一初始资产的持币价值 `HoldInitialB / 100`。 |
| `PassiveHoldShortfallB` | `PassiveHoldB - PassiveShareB`；正值表示放入池子少得。 |
| `PassiveVsHoldPct` | `100 * (PassiveShareB / PassiveHoldB - 1)`，单位为百分点。 |
| `PassivePnlB` | 固定 1 份份额相对其期初 40,000 B 的损益 `PassiveShareB - 40,000`。 |
| `ReserveErrorA` | `x - (x0 + SwapNetA + LpInA - LpOutA)`，应接近 0。 |
| `ReserveErrorB` | `y - (y0 + SwapNetB + LpInB - LpOutB)`，应接近 0。 |
| `AccountingErrorB` | `LPNetIncomeB - (PriceRevaluationB + SwapNonFeeValueB + MarketFeeB)`，应接近 0。 |

### 6.3 小时快照字段

每次运行输出 169 条快照，字段：

`time_h, reserve_a, reserve_b, shares, external_price, pool_price, pool_value_b, passive_share_b, passive_hold_b, passive_hold_shortfall_b, passive_vs_hold_pct, market_fee_b, arb_trades, lp_net_income_b, scenario, seed`

快照中的 `passive_*`、`market_fee_b`、`lp_net_income_b` 使用与期末指标相同的口径，但按当时储备、份额与外部价计算。`market_fee_b` 与 `arb_trades` 为截至该时点的累计值。

### 6.4 储备与损益会计恒等式

期末必须同时满足以下恒等式（残差指标用于核验）：

```text
(A) 期末储备 = 期初储备 + 成交净流入 + 添加 - 取出
    ReserveErrorA = x - (x0 + SwapNetA + LpInA - LpOutA) ≈ 0
    ReserveErrorB = y - (y0 + SwapNetB + LpInB - LpOutB) ≈ 0

(B) 池级损益 = 期末池价值 - 期初池价值 - 期间净存入
    LPNetIncomeB = PoolValueB - (p0*x0 + y0) - LpInValueB + LpOutValueB

(C) 池级损益 = 外部价格重估 + 成交净变动（剔除手续费） + 留池手续费
    LPNetIncomeB = PriceRevaluationB + SwapNonFeeValueB + MarketFeeB
    AccountingErrorB ≈ 0
```

核验阈值：`|ReserveErrorA|`、`|ReserveErrorB|`、`|AccountingErrorB|` 均 ≤ 1e-6（绝对）。留池手续费已经包含在储备价值中，期末估值时不得再次相加。

## 7. 极端值场景

极端值是**机制与边界**验证，不属于统计等价 family。类别型/守恒型结果精确断言；连续型结果用等价区间或解析不变量断言。两套实现都必须通过同一组场景。

| # | 场景 | 构造 | 类别型精确断言 | 连续型断言 / 不变量 |
| --- | --- | --- | --- | --- |
| X1 | 趋近零交易 | 费率 0，A→B 输入 `1e-9` A | `Success = 1`，`SlipReject = StockReject = 0` | 滑点 ≈ 0（绝对 1e-12）；`x*y` 相对误差 ≤ 1e-12 |
| X2 | 超大输入 | A→B 输入 5,000,000 A（大于 `x`） | `SlipReject = 1`，`Success = 0`，储备不变 | 滑点 > 0.03；输出量上界 < 原 `y` |
| X3 | 3% 容忍度边界 | 用 ε = 1e-9 构造滑点为 `0.03 - ε` 与 `0.03 + ε` 的订单，避免浮点相等歧义 | `0.03 - ε` 成交、`0.03 + ε` 拒绝；`Success = 1`、`SlipReject = 1` | 规范语义保持 `滑点 <= 0.03` 成交、`> 0.03` 拒绝；成交后储备变化与 `out` 公式相对误差 ≤ 1e-9 |
| X4 | 超额撤出与 1 份保留 | 从初始状态发起远大于 `x` 的移除请求（`requested_a >> x`） | `Shares == 1`（份额恰为下限）、`LPShortfall > 0`、`LPRemoves == 1` | 储备按比例保留：从初始状态直接撤出时 `x = x0/s0`、`y = y0/s0`（一般情形保留撤出前储备的 `1/s`），容差 1e-9；`x, y > 0`；`ReserveErrorA/B <= 1e-6`。修订版**不允许**把储备归零；零储备边界只属于历史 11-06 模型，不作为当前验收 |
| X5 | 零波动率 | `sigma = 0`，套利开启 | `ExternalPrice = 2.0`，`ArbTrades = 0`，`LossB = TheoryIL = 0` | 169 条快照的 `external_price` 恒为 2.0 |
| X6 | 价格极值 | 外部价格路径按 `p = max(1e-9, ...)` 钳制；分别构造趋近下限（输入 `1e-12` 被钳到 `1e-9`）与极大值 `1e12` | `TheoryIL` 满足 `0.9999 <= TheoryIL < 1`（保守下界） | `ExternalPrice >= 1e-9`；`IdealPoolB`、`PassiveShareB` 有限且非负。解析值：初始价 2.0、`p = 1e12` 时约 `0.99999717`；`p = 1e-9` 时约 `0.9999553`。`0.9999` 是两套实现共同满足的保守下界，`0.999998` 在 `p = 1e-9` 时不可达 |
| X7 | 份额下限后的再次撤出 | 先撤到 1 份，再发一次移除请求 | 第二次请求使 `LPSkipped` 增加 1、`LPRemoves` 不变、`Shares == 1` | 第二次请求储备不变；`LPShortfall` 增加请求量；`ReserveErrorA/B <= 1e-6` |
| X8 | 高大单守恒 | 对同一日历应用高清变换 | 每方向笔数不变、名义 A 总量不变、大单数 = `round(0.20*N)`、规模在档位区间 | `OrderDemandA` 与 `OrderDemandAtoB` 与基准日历相等 |
| X9 | 套利固定成本边界 | 用 ε = 1e-9 构造 `profit = 25 - ε` 与 `profit = 25 + ε` 的两种外部价 | 前者 `ArbTrades = 0`，后者 `ArbTrades = 1`；t=0 不套利；每小时最多一笔 | 执行后 `|q - p|` 严格小于执行前；规范语义保持 `profit > 25` 才执行 |
| X10 | 关闭套利对照 | 同一日历跑 `S1/ArbOffS1` 与 `S3/ArbOffS3` | 关闭时 `ArbTrades = 0`；开启时 `ArbTrades > 0` | 关闭套利时 S1 与 S3 的 `VolumeA`、`ReserveA`、`ReserveB` 逐项相等 |

两套实现可以共享场景定义与期望，但极端值检查在各自实现内部完成；Simio 侧可由人工/agent 运行后导出结果文件，pytest 只读取结果文件。

## 8. 统计验收规则

验收从「逐格一致」改为「统计等价」。主门槛用共同日历配对，复核用独立日历非配对 Welch。所有 δ 在分析前预注册，不得看完结果再调整。

### 8.1 主门槛：共同日历配对检验

对每个正式方案 `s`、每个非不变量指标 `m`，在 30 个共同日历上计算配对差：

```text
d_i = Python_i - Simio_i,  i = 1..30
d_bar = mean(d_i)
SE    = sd(d_i) / sqrt(30)
CI95  = [d_bar - 2.045 * SE, d_bar + 2.045 * SE]   # t(0.975, 29) = 2.045
```

等价判定：`CI95` 完全落在预注册区间 `[-δ_m, +δ_m]` 内。等价于在 α = 0.05 下同时拒绝「差值 ≥ δ」与「差值 ≤ -δ」两个单侧原假设（TOST）。

### 8.2 复核：独立日历非配对 Welch

Python 独立日历（n=30）与 Simio 独立日历（n=30）的均值差：

```text
diff = mean(Python_ind) - mean(Simio_ind)
SE_w = sqrt(var(Python_ind)/30 + var(Simio_ind)/30)
df_w = (SE_w^4) / [ (var(P)/30)^2/29 + (var(S)/30)^2/29 ]    # Welch–Satterthwaite
CI95_w = diff ± t(0.975, df_w) * SE_w
```

同一 δ 下判定。该结果单独报告，不替代主门槛。

### 8.3 δ 分档

| 类别 | 指标 | δ |
| --- | --- | --- |
| 金额类 | `VolumeA, FeeB, ReserveA, ReserveB, ExternalPrice, PoolPrice, LossB, LPNetIncomeB, PoolValueB, LPShortfall, OrderDemandA, OrderDemandAtoB, SwapNetA, SwapNetB, FeeTokenA, FeeTokenB, LpInA, LpInB, LpOutA, LpOutB, LpInValueB, LpOutValueB, PriceRevaluationB, SwapNonFeeValueB, ArbNetProfitB, ArbFeeMarketB, CustomerFeeMarketB, MarketFeeB, HoldInitialB, IdealPoolB, PassivePnlB, PassiveShareB, PassiveHoldB, PassiveHoldShortfallB, Shares` | 参考均值的 1% |
| 计数类 | `Arrivals, Success, SlipReject, StockReject, LPAdds, LPRemoves, LPSkipped, SmallCount, SmallFailures, MediumCount, MediumFailures, LargeCount, LargeFailures, AtoBOrders, ArbTrades, ArbGapNarrowed` | 参考均值的 1% |
| 比例类 | `SmallAvgSlip, MediumAvgSlip, LargeAvgSlip, TheoryIL`（比率，0.01 = 1%） | 0.001 绝对（0.1 个百分点） |
| 百分点类 | `PassiveVsHoldPct, RejectPct`（已乘 100） | 0.1 绝对（0.1 个百分点） |
| 残差类 | `ReserveErrorA, ReserveErrorB, AccountingErrorB` | 1e-6 绝对 |
| 路径/守恒类（不进入统计 family） | `RecordedEvents, Snapshots, CompletedEvents, FilledPath, ReserveFailurePath, SlippageFailurePath, QueueMean` | 精确断言，见 §8.4 |

「参考均值」取该方案×指标在 Simio 共同日历结果上的均值；若参考均值接近 0，则 δ 使用绝对下限（金额/计数 1e-6），并在报告中注明。

### 8.4 不变量（精确断言）

以下条件对每一行结果精确成立：

```text
Snapshots == 169
QueueMean == 0
CompletedEvents == RecordedEvents
RecordedEvents == Snapshots + Arrivals + LPAdds + LPRemoves + LPSkipped
FilledPath == Success
ReserveFailurePath == StockReject
SlippageFailurePath == SlipReject
|ReserveErrorA| <= 1e-6, |ReserveErrorB| <= 1e-6, |AccountingErrorB| <= 1e-6
ArbOff 方案 ArbTrades == 0
```

不变量检查失败直接判验收失败，不进入 BH-FDR family。

### 8.5 多重比较

- **BH-FDR**：对每个正式方案的非不变量指标（每方案 60 项），以 §8.1 的 TOST p 值（两侧单侧 p 取最大）组成 family，按 Benjamini–Hochberg 在 `q = 0.05` 下控制错误发现率。报告原始 p、调整后 p 与拒绝集合。
- **Bonferroni 关键指标**：预注册关键指标集 `K = {VolumeA, MarketFeeB, LPNetIncomeB, PassiveVsHoldPct, ArbTrades, ReserveA, LargeAvgSlip, RejectPct}`。对 `K` 中的每个方案×指标，要求 TOST p ≤ 0.05 / |K|（或等价地用 1 − 0.05/|K| 置信区间落在 δ 内）。这是硬门槛，不因 BH-FDR 通过而豁免。

### 8.6 全因子与 ANOVA

对每个指标输出完整的 2×2×2 分析。因子编码：费率 `A`（S1–S4 = −1，S5–S8 = +1）、波动率 `B`（S1,S2,S5,S6 = −1，S3,S4,S7,S8 = +1）、大单 `C`（S1,S3,S5,S7 = −1，S2,S4,S6,S8 = +1）。

- **单元格均值**：8 个方案的均值与 95% CI。
- **主效应**：`(1/4) Σ sign_A * cell_mean`，同理 `B, C`。即两个水平均值之差。
- **二阶交互**：`(1/4) Σ sign_A * sign_B * cell_mean`，同理 `A×C, B×C`。
- **三阶交互**：`(1/4) Σ sign_A * sign_B * sign_C * cell_mean`。
- **配对区间**：对每个日历先计算该对比，再对 30 个日历值取 `t(0.975,29)` 区间。
- **效应量**：报告相对 S1 的百分比变化，以及配对标准化效应量 `mean(d) / sd(d)`。
- **经典 ANOVA**：以每次日历运行为观测（每单元格 n=30）拟合固定效应模型，输出 `source, ss, df, ms, F, p, partial_eta_sq`；来源包括 `fee, sigma, mix, fee:sigma, fee:mix, sigma:mix, fee:sigma:mix, residual`，残差 df = 232。配对信息由上面的配对区间单独承担。
- **套利对照**：`S1 − ArbOffS1` 与 `S3 − ArbOffS3` 在同一日历上配对，报告 `VolumeA, ReserveA, ReserveB, PassiveVsHoldPct, ArbTrades` 的配对差与 95% CI。

## 9. 允许差异与不允许的语义差异

本节明确区分**允许差异**（实现细节）与**不允许的语义差异**（模型定义）。

### 9.1 允许的实现差异

- 独立抽样：独立日历使用各自的随机数生成器、种子与调用顺序；
- 浮点舍入与求和顺序；
- 内部数据结构、类/组件命名、模块划分；
- 满足 §5.4 不变量的具体大单晋升与让量方案；
- 事件实现细节（如用组件、事件堆或纯函数驱动），只要事件顺序与零处理时长语义一致；
- 输出文件的分块与列宽，只要满足 §6 的列名与主键契约。

### 9.2 不允许的语义差异

- 分布族与参数（到达率、规模区间、概率、波动率、费率、固定成本）；
- 事件顺序（市场 > LP > 交易）与 t=168 的包含关系；
- 普通订单、套利、LP 添加/移除的公式与判定边界（`>` 与 `>=`）；
- 指标定义与列名、快照字段与数量；
- 储备与损益会计恒等式；
- 统一 3% 滑点容忍度；
- 大单守恒不变量；
- 25 B 固定成本与每小时最多一笔套利；
- 固定 1 份对照与至少保留 1 份份额的规则。

## 10. 教师五条反馈闭环

| # | 教师反馈 | 修订机制 | 关键指标 | 交付图表 |
| --- | --- | --- | --- | --- |
| 1 | 损失的比较对象不清楚 | 固定 1 份对照投资者 + 标准 A/B 持币基准 + 理想无常损失 | `PassiveShareB, PassiveHoldB, PassiveHoldShortfallB, PassiveVsHoldPct, PassivePnlB, LossB, TheoryIL` | 期末「入池 vs 持币」对比图；无常损失金额/比例条形图 |
| 2 | 外部币价只改账面数字 | 每小时更新外部价并执行套利（25 B 固定成本、每小时最多一笔），套利改变储备与后续报价 | `ArbTrades, ArbNetProfitB, ArbGapNarrowed, SwapNetA, ReserveA, PoolPrice` | 池内价与外部价轨迹图；套利开关对照图 |
| 3 | 大单变多时总下单量也变多 | 高清大单在同方向内重分配，保持笔数与名义 A 总量 | `OrderDemandA, OrderDemandAtoB, AtoBOrders, VolumeA, LargeCount` | 守恒核对表；大单占比与成交量图 |
| 4 | 每组只跑 10 次 | 30 份共同日历、配对区间、效应量、交互作用、经典 ANOVA | 全因子主效应/交互/ANOVA 表 | 配对效应森林图；交互作用图；ANOVA 表 |
| 5 | 把「手续费减理论损失」当净收益 | 池级损益恒等式 + 储备/损益核账残差 | `LPNetIncomeB, PriceRevaluationB, SwapNonFeeValueB, MarketFeeB, ReserveErrorA, ReserveErrorB, AccountingErrorB` | 损益分解堆叠图；核账残差表 |

## 11. 证据与出处

- 公式与参数来源：修订版对齐规范草稿（参考资产，仓库外）。
- 246 次归档：`simio/results/revised/Simio逐次运行结果.csv`（240 次正式 + 6 次 ArbOff）。
- 逐格对齐报告（历史核对，不作为当前验收）：`simio/validation/revised_alignment.json`。
- 修订版模型：`simio/model/DeFiPool_Revised_20261127.spfx`（Git LFS）。
- 决策记录：`docs/adr/0002-modeling-spec-single-source.md`。
- 术语表：`GLOSSARY.md`。
