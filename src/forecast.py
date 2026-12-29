"""根据增量样本预测触发时间。"""
from __future__ import annotations


class Forecast:
    def sample(self, state, now):
        """只在主钩子上采样。不同轮次、时钟回拨、长时间空闲不连算。"""
        n, exact, _ = self.totals(state)
        if exact is None or state.get("snapshot_stale") or state.get("meter", {}).get("incomplete"):
            state["samples"] = []
            return
        points = state.get("samples", [])
        if points and (not 0 <= now - points[-1][0] <= self.FORECAST["window_seconds"] or n < points[-1][1]):
            points = []
        latest = [now, n, state["stats"]["tokens"]]
        if not points or points[-1][1:] != latest[1:]:
            points.append(latest)
        state["samples"] = [p for p in points[-5:] if now - p[0] <= self.FORECAST["window_seconds"]]

    def forecast(self, state, now):
        n, exact, _ = self.totals(state)
        tokens = state.get("stats", {}).get("tokens", 0)
        left = max(0, self.rounds_limit(state) - n)
        headroom = max(0, self.TOKENS - tokens)
        horizon = self.FORECAST["reserve_seconds"] + self.FORECAST["per_agent_seconds"] * min(self.active_children(state), 6)
        view = dict(rounds_left=left, tokens_left=headroom if tokens else None, horizon_seconds=horizon,
                    warning=False, urgent=False)
        points = state.get("samples", [])
        if (not self.FORECAST["enabled"] or len(points) < 3 or exact is None or state.get("snapshot_stale")
                or state.get("meter", {}).get("incomplete") or not 0 <= now - points[-1][0] <= self.FORECAST["window_seconds"]):
            return view
        first, last = points[0], points[-1]
        span = last[0] - first[0]
        if span < 5 or last[1:] != [n, tokens]:
            return view
        estimates = []
        if n > first[1]:
            rate = (n - first[1]) / span
            view["responses_per_minute"] = round(rate * 60, 1)
            estimates.append((left / rate, "rounds", n >= 30,
                              n >= (self.PARALLEL_WARN if self.active_children(state) else self.SOLO_WRAP)))
        # 上下文下降或最早一次尚无统计时，不把上下文跳变当成稳定增长。
        if first[2] and tokens > first[2] and all(a[2] <= b[2] for a, b in zip(points, points[1:])):
            growth = (tokens - first[2]) / span
            estimates.append((headroom / growth, "tokens", tokens >= self.TOKENS * 125 / 180, tokens >= self.TOKENS * 165 / 180))
        for seconds, kind, warn, urgent in sorted(estimates):
            if "seconds_left" not in view:
                view.update(seconds_left=round(seconds, 1), nearest=kind)
            if warn and seconds <= 2 * horizon:
                view["warning"] = True
            if urgent and seconds <= horizon:
                view.update(urgent=True, cause=kind)
        return view
