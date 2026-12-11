import { useEffect, useRef, useState, type ReactNode } from "react"
import { ChevronLeft, ChevronRight, Maximize2, Minimize2, RotateCcw, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { CandleChart } from "@/components/candle-chart"
import { RuleTradesTable, SideBadge } from "@/components/common"
import { cn } from "@/lib/utils"
import { chartTradesFromOptionFills, fmtNum, fmtPts, fmtRs, pnlClass, prettyReason, tradesFromSignals, usePoll, withoutSupersededExitSignals, type DayData, type KeyLevelDay, type OptionTrade, type Signal } from "@/lib/api"

/** "auto": recorded trades, or the backtest for days before paper trading started. */
export type DayMode = "auto" | "backtest" | "paper"

export function DayDetail({
  date,
  mode = "auto",
  strategy = "midpoint",
  compact = false,
  chartOnly = false,
  allowTimeframeSwitch = false,
  headerLeading,
  headerTrailing,
  simpleChart = false,
  symbol,
  height,
  focusTime,
  activeTrade,
}: {
  date: string | null
  mode?: DayMode
  strategy?: string
  compact?: boolean
  chartOnly?: boolean
  allowTimeframeSwitch?: boolean
  headerLeading?: ReactNode
  headerTrailing?: ReactNode
  simpleChart?: boolean
  symbol?: "NIFTY" | "SENSEX"
  height?: string
  focusTime?: string
  activeTrade?: any
}) {
  const isSensexStrategy = Boolean(
    symbol === "SENSEX" ||
    (!symbol && strategy && (strategy === "sensex_runner" || strategy.includes("sensex")))
  )
  const isNiftyStrategy = Boolean(
    symbol === "NIFTY" ||
    (!symbol && strategy && (strategy === "trend_runner" || strategy.includes("nifty") || strategy.includes("pivot") || strategy === "pivot_runner"))
  )
  const singleIndexOnly = Boolean(symbol || isSensexStrategy || isNiftyStrategy || compact || simpleChart)
  const [timeframe, setTimeframe] = useState<"1m" | "5m">("1m")
  const [chartHeightMode, setChartHeightMode] = useState<"normal" | "tall" | "xl">(compact ? "normal" : "tall")
  const [chartLayout, setChartLayout] = useState<"both" | "primary" | "secondary">(
    singleIndexOnly ? "primary" : "both"
  )
  const [primaryResetKey, setPrimaryResetKey] = useState(0)
  const [secondaryResetKey, setSecondaryResetKey] = useState(0)
  const [showEMA200, setShowEMA200] = useState<boolean>(() => {
    try {
      const v = localStorage.getItem("chart_show_ema200")
      return v !== "false"
    } catch {
      return true
    }
  })
  const toggleEMA200 = () => {
    setShowEMA200((prev) => {
      const next = !prev
      try {
        localStorage.setItem("chart_show_ema200", String(next))
      } catch {}
      return next
    })
  }
  const useFiveMinute = allowTimeframeSwitch && timeframe === "5m"
  const primarySymbol = isSensexStrategy ? "SENSEX" : "NIFTY"
  const secondarySymbol = isSensexStrategy ? "NIFTY" : "SENSEX"
  const day = usePoll<DayData>(date && `/api/day?date=${date}&symbol=${primarySymbol}${strategy ? `&strategy=${strategy}` : ""}${allowTimeframeSwitch ? "&full=1" : ""}`)
  const secondaryDay = usePoll<DayData>(date && !singleIndexOnly && (chartLayout === "both" || chartLayout === "secondary") ? `/api/day?date=${date}&symbol=${secondarySymbol}${allowTimeframeSwitch ? "&full=1" : ""}` : null)
  const currentIstDate = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Kolkata" }).format(new Date())
  const keyLevelDay = usePoll<KeyLevelDay>(date && useFiveMinute && !isSensexStrategy ? `/api/key-level-day?date=${date}` : null, useFiveMinute && date === currentIstDate ? 1000 : 0)
  const signals = day.data?.signals ?? []
  const paperTrades = day.data?.paper_trades ?? []
  const allFills = day.data?.option_trades ?? []
  const isStrategyFiltered = strategy && strategy !== "all"
  const fills = isStrategyFiltered
    ? allFills.filter((f) => {
        const m = (f.mode || "").toUpperCase()
        if (strategy === "trend_runner" || strategy === "trend_runner_10y" || strategy === "10y" || strategy === "trend" || strategy === "vix_runner" || strategy === "vix_trend" || strategy === "trend_expansion") {
          return m.includes("TREND")
        }
        if (strategy === "sensex_runner" || strategy === "sensex" || strategy === "sensex_trend") {
          return m.includes("TREND") || m.includes("SENSEX")
        }
        if (strategy === "compression_scalp" || strategy === "scalper" || strategy === "sniper" || strategy === "scalp" || strategy === "micro_scalp") {
          return m.includes("SCALP")
        }
        if (strategy === "midpoint") {
          return m.includes("MIDPOINT") || (!m.includes("TREND") && !m.includes("SCALP") && !m.includes("KEYLEVEL") && !m.includes("HEROZERO"))
        }
        if (strategy === "key_levels" || strategy === "key_level" || strategy === "sensex_key_levels" || strategy === "nifty_key_levels") {
          return m.includes("KEYLEVEL")
        }
        if (strategy === "hero_zero") {
          return m.includes("HEROZERO")
        }
        return true
      })
    : allFills
  const visibleSignals = (!isStrategyFiltered || strategy === "midpoint") ? withoutSupersededExitSignals(signals, fills) : []
  const actual = mode === "backtest" ? [] : tradesFromSignals(visibleSignals)
  const hasRecordedTrades = paperTrades.length > 0 || fills.length > 0
  const firstPaperDate = day.data?.first_paper_date
  const preLive = mode === "auto" && !actual.length && !hasRecordedTrades && date != null && (!firstPaperDate || date < firstPaperDate)
  const isBacktest = mode === "backtest" || preLive
  const useBacktest = isBacktest
  const trades = isBacktest ? (day.data?.trades ?? []) : actual
  const spotTrades = useFiveMinute
    ? (keyLevelDay.data?.trades ?? [])
    : isBacktest
    ? trades
    : fills.length ? chartTradesFromOptionFills(fills) : (trades.length ? trades : (day.data?.trades ?? []))
  const chartTrades = useFiveMinute
    ? (keyLevelDay.data?.trades ?? [])
    : isBacktest
    ? trades
    : fills.length ? chartTradesFromOptionFills(fills) : spotTrades
  const chartCandles = useFiveMinute ? keyLevelDay.data?.candles : day.data?.candles
  const chartLoading = useFiveMinute ? keyLevelDay.loading : day.loading

  // Primary price metrics (official exchange prev_close, fallback to today open)
  const primaryLastCandle = chartCandles && chartCandles.length > 0 ? chartCandles[chartCandles.length - 1] : undefined
  const primaryPrice = primaryLastCandle?.close
  const primaryFirstCandle = chartCandles && chartCandles.length > 0 ? chartCandles[0] : undefined
  const primaryPrevClose = day.data?.prev_close
  const primaryBase = (primaryPrevClose && primaryPrevClose > 0) ? primaryPrevClose : (primaryFirstCandle?.open || 0)
  const primaryChangePts = primaryLastCandle && primaryBase ? primaryLastCandle.close - primaryBase : 0
  const primaryChangePct = primaryBase ? (primaryChangePts / primaryBase) * 100 : 0

  // Secondary price metrics
  const secondaryCandles = secondaryDay.data?.candles ?? []
  const secondarySetup = secondaryDay.data?.setup
  const hasSecondary = !singleIndexOnly && secondaryCandles.length > 0
  const secondaryLastCandle = hasSecondary ? secondaryCandles[secondaryCandles.length - 1] : undefined
  const secondaryPrice = secondaryLastCandle?.close
  const secondaryFirstCandle = hasSecondary ? secondaryCandles[0] : undefined
  const secondaryPrevClose = secondaryDay.data?.prev_close
  const secondaryBase = (secondaryPrevClose && secondaryPrevClose > 0) ? secondaryPrevClose : (secondaryFirstCandle?.open || 0)
  const secondaryChangePts = secondaryLastCandle && secondaryBase ? secondaryLastCandle.close - secondaryBase : 0
  const secondaryChangePct = secondaryBase ? (secondaryChangePts / secondaryBase) * 100 : 0

  const spotPoints = spotTrades.reduce((sum: number, trade: any) => sum + trade.pnl_points, 0)
  const fillsPnl = fills.reduce((sum: number, fill: any) => sum + (fill.net_rs ?? fill.pnl_rs), 0)
  const pnlText = fills.length && !isBacktest ? fmtRs(fillsPnl) : `${fmtPts(spotPoints)} pts`
  const pnlValue = fills.length && !isBacktest ? fillsPnl : spotPoints

  const s = day.data?.setup
  const tradeList = isBacktest
    ? <RuleTradesTable trades={trades} empty="No backtest trades this day." />
    : fills.length
    ? <FillsTable fills={fills} signals={visibleSignals} empty="No paper/live trades this day." />
    : useFiveMinute
    ? <RuleTradesTable trades={chartTrades} empty="No Key Levels trades this day." />
    : <RuleTradesTable trades={trades.length ? trades : chartTrades} empty="No paper/live trades this day." />


  // Render Charts grid block (reusable in compact and regular view)
  const renderCharts = (_isCompactView?: boolean) => {
    const isDual = !simpleChart && chartLayout === "both" && hasSecondary
    const chartHeightClass = height
      ? height
      : simpleChart
      ? "h-[600px] min-h-[540px]"
      : compact
      ? "h-[440px] min-h-[380px]"
      : isDual
      ? chartHeightMode === "normal"
        ? "h-[clamp(480px,56vh,620px)] min-h-[480px]"
        : chartHeightMode === "xl"
        ? "h-[clamp(760px,84vh,960px)] min-h-[720px]"
        : "h-[clamp(620px,72vh,780px)] min-h-[580px]"
      : chartHeightMode === "normal"
      ? "h-[clamp(580px,68vh,720px)] min-h-[540px]"
      : chartHeightMode === "xl"
      ? "h-[clamp(820px,88vh,1050px)] min-h-[800px]"
      : "h-[clamp(680px,78vh,880px)] min-h-[640px]"

    return (
    <div className={cn(
      "w-full",
      height?.includes("h-full") && "h-full min-h-0 flex-1",
      isDual ? "grid grid-cols-1 lg:grid-cols-2 gap-3" : "flex flex-col gap-3"
    )}>
      {/* PRIMARY CHART CARD (SENSEX for Sensex strategy, NIFTY 50 otherwise) */}
      {(chartLayout === "both" || chartLayout === "primary" || !hasSecondary) && (
        <div className={cn(
          "rounded-xl border border-border/60 bg-card shadow-xs flex flex-col overflow-hidden",
          height?.includes("h-full") && "h-full min-h-0 flex-1"
        )}>
          <div className="flex items-center justify-between border-b border-border/40 px-3.5 py-2 shrink-0 bg-muted/15 gap-2">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="text-xs font-bold tracking-tight text-foreground whitespace-nowrap">
                {primarySymbol === "SENSEX" ? "SENSEX" : "NIFTY 50"}
              </span>
              <span className="text-[10px] font-semibold text-muted-foreground bg-muted/60 px-1.5 py-0.5 rounded">
                {useFiveMinute ? "5m" : "1m"}
              </span>
              {primaryLastCandle && (
                <div className="flex items-baseline gap-1.5 font-mono">
                  <span className="font-bold text-xs text-foreground">{fmtNum(primaryPrice ?? 0)}</span>
                  <span className={`text-[11px] font-semibold ${pnlClass(primaryChangePts)}`}>
                    {primaryChangePts >= 0 ? "+" : ""}{primaryChangePts.toFixed(1)} ({primaryChangePct >= 0 ? "+" : ""}{primaryChangePct.toFixed(2)}%)
                  </span>
                </div>
              )}
              {day.data?.vix?.close != null && (
                <div
                  className="flex items-baseline gap-1 px-2 py-0.5 rounded border border-border/60 bg-muted/40 font-mono shadow-2xs shrink-0"
                  title={`India VIX for ${date ?? day.data?.date}: ${day.data.vix.close.toFixed(2)}${day.data.vix.prev_close ? ` (prev ${day.data.vix.prev_close.toFixed(2)})` : ""}`}
                >
                  <span className="text-[10px] font-bold text-muted-foreground uppercase tracking-wider">VIX</span>
                  <span className="text-xs font-bold text-foreground">{day.data.vix.close.toFixed(2)}</span>
                  {day.data.vix.change_pct != null && (
                    <span className={cn(
                      "text-[11px] font-semibold",
                      day.data.vix.change_pct > 0 ? "text-amber-500 dark:text-amber-400" : day.data.vix.change_pct < 0 ? "text-sky-500 dark:text-sky-400" : "text-muted-foreground"
                    )}>
                      {day.data.vix.change_pct >= 0 ? "+" : ""}{day.data.vix.change_pct.toFixed(2)}%
                      {day.data.vix.change_pts != null && ` (${day.data.vix.change_pts >= 0 ? "+" : ""}${day.data.vix.change_pts.toFixed(2)})`}
                    </span>
                  )}
                </div>
              )}
            </div>
            <div className="flex items-center gap-2">
              {headerTrailing}
              {allowTimeframeSwitch && (
                <Tabs value={timeframe} onValueChange={(value) => setTimeframe(value as "1m" | "5m")}>
                  <TabsList className="h-6 p-0.5 bg-muted/60">
                    <TabsTrigger value="1m" className="text-[10px] h-5 px-2">1m</TabsTrigger>
                    <TabsTrigger value="5m" className="text-[10px] h-5 px-2">5m</TabsTrigger>
                  </TabsList>
                </Tabs>
              )}
              {!simpleChart && !headerTrailing && (fills.length > 0 || trades.length > 0) && (
                <span className={cn(
                  "text-[11px] font-mono font-bold px-2 py-0.5 rounded border shadow-2xs whitespace-nowrap",
                  pnlValue >= 0 ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30" : "bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/30"
                )}>
                  P&amp;L {pnlText}
                </span>
              )}
              {!simpleChart && !useFiveMinute && (!isStrategyFiltered || strategy === "midpoint" || strategy === "midpoint_confirmation") && s?.mid != null && (
                <span className="text-[10px] font-mono text-amber-500 font-bold bg-amber-500/10 px-2 py-0.5 rounded border border-amber-500/25">
                  MID {fmtNum(s.mid)}
                </span>
              )}
              <button
                type="button"
                onClick={toggleEMA200}
                className={cn(
                  "h-6 px-2 rounded text-[11px] font-bold border transition-all flex items-center gap-1 cursor-pointer",
                  showEMA200
                    ? "bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/40 shadow-2xs"
                    : "bg-muted/40 text-muted-foreground border-transparent hover:text-foreground"
                )}
                title="Toggle 200 EMA Line"
              >
                <span className="w-2 h-0.5 bg-amber-500 rounded-full inline-block" />
                <span>200 EMA</span>
              </button>
              <button
                type="button"
                onClick={() => setPrimaryResetKey((k) => k + 1)}
                className="text-muted-foreground hover:text-foreground p-1 rounded hover:bg-muted/60 transition-colors cursor-pointer"
                title={`Reset ${primarySymbol} zoom to full day`}
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
              {!simpleChart && hasSecondary && (
                <button
                  type="button"
                  onClick={() => setChartLayout(chartLayout === "primary" ? "both" : "primary")}
                  className="text-muted-foreground hover:text-foreground p-1 rounded hover:bg-muted/60 transition-colors"
                  title={chartLayout === "primary" ? "Restore side-by-side view" : `Maximize ${primarySymbol} chart`}
                >
                  {chartLayout === "primary" ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
                </button>
              )}
            </div>
          </div>
          <div className={cn("p-1 w-full flex-1 flex flex-col", chartHeightClass)}>
            {chartLoading && !chartCandles ? (
              <div className={cn("relative w-full", chartHeightClass)}>
                <Skeleton className={cn("w-full", chartHeightClass)} />
              </div>
            ) : useFiveMinute && keyLevelDay.error ? (
              <p className="py-16 text-center text-sm text-red-500">5-minute chart failed: {keyLevelDay.error}</p>
            ) : chartCandles?.length ? (
              <CandleChart
                date={date ?? day.data?.date ?? keyLevelDay.data?.date ?? ""}
                candles={chartCandles}
                forming={useFiveMinute ? keyLevelDay.data?.forming ?? undefined : day.data?.forming}
                currentPrice={useFiveMinute ? keyLevelDay.data?.current_price ?? undefined : day.data?.forming?.close}
                setup={s}
                trades={chartTrades}
                boxes={day.data?.boxes ?? []}
                keyLevelZone={useFiveMinute ? (keyLevelDay.data?.key_level_zone ?? s?.key_level_zone) : (s?.key_level_zone ?? null)}
                showKeyLevels={strategy?.includes("key_level")}
                showTradeLevels={true}
                activeTrade={activeTrade}
                hideHoverHUD={true}
                hideToolbar={simpleChart}
                showEMA200={showEMA200}
                strategy={strategy}
                className={cn("w-full", chartHeightClass, simpleChart && "border-0 shadow-none rounded-none")}
                zoomable
                fullDay={true}
                focusTime={focusTime ?? activeTrade?.entry}
                resetKey={`${chartLayout}|${primaryResetKey}`}
              />
            ) : (
              <p className="py-24 text-center text-sm text-muted-foreground">No {primarySymbol} candles for this day.</p>
            )}
          </div>
        </div>
      )}

      {/* SECONDARY CHART CARD */}
      {hasSecondary && (chartLayout === "both" || chartLayout === "secondary") && (
        <div className="rounded-xl border border-border/50 bg-card shadow-2xs flex flex-col overflow-hidden">
          <div className="flex items-center justify-between border-b border-border/40 px-3.5 py-2 shrink-0 bg-muted/15 gap-2">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="text-xs font-bold tracking-tight text-foreground whitespace-nowrap">
                {secondarySymbol === "SENSEX" ? "SENSEX" : "NIFTY 50"}
              </span>
              <span className="text-[10px] font-semibold text-muted-foreground bg-muted/60 px-1.5 py-0.5 rounded">1m</span>
              {secondaryLastCandle && (
                <div className="flex items-baseline gap-1.5 font-mono">
                  <span className="font-bold text-xs text-foreground">{fmtNum(secondaryPrice ?? 0)}</span>
                  <span className={`text-[11px] font-semibold ${pnlClass(secondaryChangePts)}`}>
                    {secondaryChangePts >= 0 ? "+" : ""}{secondaryChangePts.toFixed(1)} ({secondaryChangePct >= 0 ? "+" : ""}{secondaryChangePct.toFixed(2)}%)
                  </span>
                </div>
              )}
              {(secondaryDay.data?.vix?.close != null || day.data?.vix?.close != null) && (() => {
                const vx = secondaryDay.data?.vix ?? day.data?.vix
                if (!vx?.close) return null
                return (
                  <div
                    className="flex items-baseline gap-1 px-2 py-0.5 rounded border border-border/60 bg-muted/40 font-mono shadow-2xs shrink-0"
                    title={`India VIX for ${date ?? secondaryDay.data?.date}: ${vx.close.toFixed(2)}${vx.prev_close ? ` (prev ${vx.prev_close.toFixed(2)})` : ""}`}
                  >
                    <span className="text-[10px] font-bold text-muted-foreground uppercase tracking-wider">VIX</span>
                    <span className="text-xs font-bold text-foreground">{vx.close.toFixed(2)}</span>
                    {vx.change_pct != null && (
                      <span className={cn(
                        "text-[11px] font-semibold",
                        vx.change_pct > 0 ? "text-amber-500 dark:text-amber-400" : vx.change_pct < 0 ? "text-sky-500 dark:text-sky-400" : "text-muted-foreground"
                      )}>
                        {vx.change_pct >= 0 ? "+" : ""}{vx.change_pct.toFixed(2)}%
                        {vx.change_pts != null && ` (${vx.change_pts >= 0 ? "+" : ""}${vx.change_pts.toFixed(2)})`}
                      </span>
                    )}
                  </div>
                )
              })()}
            </div>
            <div className="flex items-center gap-2">
              {secondarySetup?.mid != null && (
                <span className="text-[10px] font-mono text-amber-500 font-bold bg-amber-500/10 px-2 py-0.5 rounded border border-amber-500/25">
                  MID {fmtNum(secondarySetup.mid)}
                </span>
              )}
              <button
                type="button"
                onClick={() => setSecondaryResetKey((k) => k + 1)}
                className="text-muted-foreground hover:text-foreground p-1 rounded hover:bg-muted/60 transition-colors"
                title={`Reset ${secondarySymbol} zoom to full day`}
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => setChartLayout(chartLayout === "secondary" ? "both" : "secondary")}
                className="text-muted-foreground hover:text-foreground p-1 rounded hover:bg-muted/60 transition-colors"
                title={chartLayout === "secondary" ? "Restore side-by-side view" : `Maximize ${secondarySymbol} chart`}
              >
                {chartLayout === "secondary" ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
              </button>
            </div>
          </div>
          <div className={cn("p-1 w-full flex-1 flex flex-col", chartHeightClass)}>
            {secondaryDay.loading && !secondaryCandles.length ? (
              <div className={cn("w-full", chartHeightClass)}>
                <Skeleton className={cn("w-full", chartHeightClass)} />
              </div>
            ) : secondaryCandles.length ? (
              <CandleChart
                date={date ?? secondaryDay.data?.date ?? ""}
                candles={secondaryCandles}
                forming={secondaryDay.data?.forming}
                currentPrice={secondaryPrice}
                setup={secondarySetup}
                trades={[]}
                keyLevelZone={secondarySetup?.key_level_zone ?? null}
                showKeyLevels={false}
                showTradeLevels={false}
                hideHoverHUD={true}
                hideToolbar={simpleChart}
                showEMA200={showEMA200}
                strategy={strategy}
                className={cn("w-full", chartHeightClass, simpleChart && "border-0 shadow-none rounded-none")}
                zoomable
                fullDay={true}
                resetKey={`${chartLayout}|${secondaryResetKey}`}
              />
            ) : (
              <p className="py-24 text-center text-sm text-muted-foreground">No {secondarySymbol} candles for this day.</p>
            )}
          </div>
        </div>
      )}
    </div>
    )
  }

  if (simpleChart) {
    return (
      <div className={cn("w-full flex flex-col", height?.includes("h-full") && "h-full min-h-0 flex-1")}>
        {renderCharts(true)}
      </div>
    )
  }

  if (compact) {
    return (
      <div className="flex flex-col gap-4">
        <div className="flex items-center justify-between gap-3 flex-wrap w-full">
          <div className="flex items-center gap-2">
            <span className="text-xs sm:text-sm text-muted-foreground font-medium">
              {useFiveMinute ? "5-minute Key Levels view" : "1-minute full-session view"}
            </span>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            {hasSecondary && (
              <div className="flex items-center rounded-lg border bg-muted/30 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setChartLayout("both")}
                  className={cn(
                    "rounded-md px-2 py-0.5 font-medium transition-colors",
                    chartLayout === "both" ? "bg-background text-foreground shadow-xs font-semibold" : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  Both
                </button>
                <button
                  type="button"
                  onClick={() => setChartLayout("primary")}
                  className={cn(
                    "rounded-md px-2 py-0.5 font-medium transition-colors",
                    chartLayout === "primary" ? "bg-background text-foreground shadow-xs font-semibold" : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  {primarySymbol === "SENSEX" ? "Sensex" : "Nifty"}
                </button>
                <button
                  type="button"
                  onClick={() => setChartLayout("secondary")}
                  className={cn(
                    "rounded-md px-2 py-0.5 font-medium transition-colors",
                    chartLayout === "secondary" ? "bg-background text-foreground shadow-xs font-semibold" : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  {secondarySymbol === "SENSEX" ? "Sensex" : "Nifty"}
                </button>
              </div>
            )}
            {allowTimeframeSwitch && (
              <Tabs value={timeframe} onValueChange={(value) => setTimeframe(value as "1m" | "5m")}>
                <TabsList className="h-7 p-0.5"><TabsTrigger value="1m" className="text-xs h-6 px-2.5">1 min</TabsTrigger><TabsTrigger value="5m" className="text-xs h-6 px-2.5">5 min</TabsTrigger></TabsList>
              </Tabs>
            )}
            <div className="flex items-center rounded-lg border border-border/60 bg-muted/30 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setChartHeightMode("normal")}
                className={cn(
                  "rounded px-2 py-0.5 text-[11px] font-medium transition-colors",
                  chartHeightMode === "normal" ? "bg-background text-foreground shadow-xs font-bold" : "text-muted-foreground hover:text-foreground"
                )}
                title="Standard height (~540px)"
              >
                Normal
              </button>
              <button
                type="button"
                onClick={() => setChartHeightMode("tall")}
                className={cn(
                  "rounded px-2 py-0.5 text-[11px] font-medium transition-colors",
                  chartHeightMode === "tall" ? "bg-background text-foreground shadow-xs font-bold" : "text-muted-foreground hover:text-foreground"
                )}
                title="Tall spacious height (~740px)"
              >
                Tall
              </button>
              <button
                type="button"
                onClick={() => setChartHeightMode("xl")}
                className={cn(
                  "rounded px-2 py-0.5 text-[11px] font-medium transition-colors",
                  chartHeightMode === "xl" ? "bg-background text-foreground shadow-xs font-bold" : "text-muted-foreground hover:text-foreground"
                )}
                title="Extra large cinema height (~900px)"
              >
                XL
              </button>
            </div>
          </div>
        </div>

        {renderCharts(true)}
        {!chartOnly && tradeList}
      </div>
    )
  }

  return (
    <div className="w-full max-w-[1600px] mx-auto px-4 sm:px-6 lg:px-8 py-5 flex flex-col gap-5 pb-20">
      {/* Sleek Action / Header Bar with plenty of breathing space */}
      <div className="flex items-center justify-between gap-3 rounded-lg border border-border/40 bg-card/80 px-3 py-1.5 text-xs shadow-2xs backdrop-blur shrink-0">
        <div className="flex items-center gap-2.5 flex-wrap min-w-0">
          {headerLeading ? (
            headerLeading
          ) : (
            <div className="flex items-center gap-2 min-w-0">
              <span className="font-bold text-sm tracking-tight text-foreground whitespace-nowrap">Day viewer</span>
              {hasSecondary && (
                <span className="hidden sm:inline text-xs text-muted-foreground font-normal">
                  ({primarySymbol === "SENSEX" ? "SENSEX & NIFTY 50" : "NIFTY 50 & SENSEX"})
                </span>
              )}
            </div>
          )}
          {allowTimeframeSwitch && (
            <Tabs value={timeframe} onValueChange={(value) => setTimeframe(value as "1m" | "5m")}>
              <TabsList className="h-6.5 p-0.5">
                <TabsTrigger value="1m" className="text-xs px-2 py-0.5 h-5.5 font-medium">1m</TabsTrigger>
                <TabsTrigger value="5m" className="text-xs px-2 py-0.5 h-5.5 font-medium">5m</TabsTrigger>
              </TabsList>
            </Tabs>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {hasSecondary && (
            <div className="inline-flex rounded-md border border-border/60 bg-muted/40 p-0.5 text-xs font-medium">
              <button
                type="button"
                onClick={() => setChartLayout("both")}
                className={cn(
                  "rounded px-2.5 py-0.5 transition-all",
                  chartLayout === "both" ? "bg-background text-foreground shadow-2xs font-bold" : "text-muted-foreground hover:text-foreground"
                )}
              >
                Side by Side
              </button>
              <button
                type="button"
                onClick={() => setChartLayout("primary")}
                className={cn(
                  "rounded px-2.5 py-0.5 transition-all",
                  chartLayout === "primary" ? "bg-background text-foreground shadow-2xs font-bold" : "text-muted-foreground hover:text-foreground"
                )}
              >
                {primarySymbol === "SENSEX" ? "Sensex" : "Nifty"}
              </button>
              <button
                type="button"
                onClick={() => setChartLayout("secondary")}
                className={cn(
                  "rounded px-2.5 py-0.5 transition-all",
                  chartLayout === "secondary" ? "bg-background text-foreground shadow-2xs font-bold" : "text-muted-foreground hover:text-foreground"
                )}
              >
                {secondarySymbol === "SENSEX" ? "Sensex" : "Nifty"}
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Side-by-Side Charts placed directly without nested card borders */}
      {renderCharts(false)}

      <Card className="min-w-0">
        <div className="flex items-center justify-between px-3.5 py-2 border-b border-border/40">
          <span className="text-xs font-semibold">{useBacktest ? "Backtest trades" : "Paper/live trades"}</span>
          <span className="text-[11px] text-muted-foreground">{date ?? "Selected day"}</span>
        </div>
        <CardContent className="p-3">
          <div className="overflow-x-auto">{tradeList}</div>
        </CardContent>
      </Card>
    </div>
  )
}


export function FillsTable({ fills, signals = [], empty = "No option trades." }: { fills: OptionTrade[]; signals?: Signal[]; empty?: string }) {
  if (!fills.length) return <p className="py-6 text-center text-sm text-muted-foreground">{empty}</p>
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Option</TableHead>
          {fills.some((fill) => fill.level != null) && <TableHead className="text-right">Level</TableHead>}
          <TableHead>In</TableHead>
          <TableHead>Out</TableHead>
          <TableHead>Trigger → exit</TableHead>
          <TableHead className="text-right">Net P&L</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {fills.map((f, i) => {
          const entrySignal = signals.find((signal) => signal.event === "ENTRY" && signal.side === f.side && signal.entry_time.slice(0, 5) === f.entry)
          return (
          <TableRow key={i} className="bg-transparent hover:bg-muted/20">
            <TableCell>
              <div className="flex items-center gap-1.5 flex-wrap">
                <SideBadge side={f.side} />
                <span className="font-semibold text-foreground">{f.option}</span>
                {f.mode && f.mode.toUpperCase().includes("LIVE") ? (
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.2 rounded text-[9px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
                    <span className="size-1.5 rounded-full bg-emerald-500 animate-pulse" />
                    LIVE
                  </span>
                ) : (
                  <span className="inline-flex items-center px-1.5 py-0.2 rounded text-[9px] font-semibold bg-amber-500/15 text-amber-400 border border-amber-500/30">
                    PAPER
                  </span>
                )}
              </div>
              <div className="text-xs text-muted-foreground">{f.qty} qty · {f.mode}</div>
            </TableCell>
            {fills.some((fill) => fill.level != null) && <TableCell className="text-right tabular-nums">{fmtNum(f.level)}</TableCell>}
            <TableCell className="tabular-nums">
              <div>{f.entry}</div>
              <div className="text-xs text-muted-foreground">NIFTY {fmtNum(f.nifty_in)}</div>
            </TableCell>
            <TableCell className="tabular-nums">
              <div>{f.exit}</div>
              <div className="text-xs text-muted-foreground">NIFTY {fmtNum(f.nifty_out)}</div>
            </TableCell>
            <TableCell className="text-xs text-muted-foreground">{f.trigger_label ?? (entrySignal ? prettyReason(entrySignal.reason) : "signal")} → {prettyReason(f.exit_reason)}</TableCell>
            <TableCell className={cn("text-right font-medium tabular-nums", pnlClass(f.net_rs ?? f.pnl_rs))}>
              {fmtRs(f.net_rs ?? f.pnl_rs)}
              {f.net_rs != null && <div className="text-[10px] font-normal text-muted-foreground">buy {fmtRs(f.buy_price)} · sell {fmtRs(f.sell_price)} · gross {fmtRs(f.pnl_rs)} · fees {fmtRs(f.charges_rs ?? 0)}</div>}
            </TableCell>
          </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

/** Inline day view (chart + trades) shown under the calendar; scrolls into view when a day is picked. */
export function DayPanel({ date, mode, strategy = "midpoint", days, onPick, onClose, allowTimeframeSwitch = false }: {
  date: string | null
  mode: DayMode
  strategy?: string
  days: string[]
  onPick: (date: string) => void
  onClose: () => void
  allowTimeframeSwitch?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  const opened = date != null
  useEffect(() => {
    if (opened) ref.current?.scrollIntoView({ behavior: "smooth", block: "start" })
  }, [opened])
  if (!date) return null
  const sorted = [...days].sort()
  const idx = sorted.indexOf(date)
  const prev = idx > 0 ? sorted[idx - 1] : undefined
  const next = idx >= 0 && idx < sorted.length - 1 ? sorted[idx + 1] : undefined
  return (
    <div ref={ref} className="scroll-mt-20 w-full">
      <Card className="w-full">
        <CardHeader>
          <CardTitle>{mode === "backtest" ? "Backtest day" : "Paper day"}</CardTitle>
          <CardDescription>Arrows on the chart mark entries and exits</CardDescription>
          <CardAction className="flex items-center gap-2">
            <Button variant="outline" size="icon-sm" aria-label="Previous day" disabled={!prev} onClick={() => prev && onPick(prev)}><ChevronLeft /></Button>
            <span className="min-w-28 text-center text-sm font-medium tabular-nums">
              {new Date(`${date}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short", year: "numeric" })}
            </span>
            <Button variant="outline" size="icon-sm" aria-label="Next day" disabled={!next} onClick={() => next && onPick(next)}><ChevronRight /></Button>
            <Button variant="ghost" size="icon-sm" aria-label="Close day" onClick={onClose}><X /></Button>
          </CardAction>
        </CardHeader>
        <CardContent>
          <DayDetail key={`${date}-${strategy}`} date={date} mode={mode} strategy={strategy} compact allowTimeframeSwitch={allowTimeframeSwitch} />
        </CardContent>
      </Card>
    </div>
  )
}
