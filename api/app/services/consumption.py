"""Backoffice cost reporting. Never read prompts, media URLs or provider request keys."""
from collections import defaultdict
from datetime import datetime

from sqlalchemy import case, func, or_

from app.models import Business, ImageUsage, MediaAllowance, MediaAttempt, ModelUsage
from app.services import media_allowances as limits


def empty():
    return {"images_usd": 0., "models_usd": 0., "videos_usd": 0., "audio_usd": 0.,
            "model_calls": 0, "image_calls": 0, "video_calls": 0, "audio_calls": 0,
            "held_usd": 0., "ceiling_usd": 0., "pending": 0, "failed": 0, "total_usd": 0.}


def totals(db, users, months, now):
    """Fixed number of aggregate queries, independent of account count.

    Old image attempts had no link to ImageUsage. Read their image logs only.
    New calls use the independently committed ledger even if a post rolled back.
    """
    result = defaultdict(lambda: defaultdict(empty))
    since = datetime.strptime(months[-1], "%Y-%m")
    for table, kind in ((ImageUsage, "image"), (ModelUsage, "model")):
        month = func.strftime("%Y-%m", table.created_at)
        rows = (db.query(Business.user_id, month, func.sum(table.est_cost_usd), func.count(table.id))
                .join(Business, Business.id == table.business_id)
                .filter(Business.user_id.in_(users), table.attempt_id.is_(None),
                        table.created_at >= since, table.created_at <= now)
                .group_by(Business.user_id, month))
        for user_id, key, cost, calls in rows:
            cell = result[user_id][key]
            cell[kind + "s_usd"] += cost or 0
            cell[kind + "_calls"] += calls
            cell["total_usd"] += cost or 0

    a = MediaAttempt
    month = func.strftime("%Y-%m", a.created_at)
    kind = case((a.model == "whisper-1", "audio"), (a.kind == "assistant", "model"), else_=a.kind)
    rows = (db.query(a.user_id, month, kind, a.state, a.basis, func.sum(a.cost_microusd),
                     func.sum(a.reserved_microusd), func.count(a.id))
            .filter(a.user_id.in_(users), a.created_at >= since, a.created_at <= now,
                    or_(a.kind != "image", a.operation != "", a.state.in_(["reserved", "unknown"])))
            .group_by(a.user_id, month, kind, a.state, a.basis))
    for uid, key, group, state, basis, cost, reserved, count in rows:
        cell = result[uid][key]
        cell[group + "_calls"] += count
        if state in {"reserved", "unknown"}:
            cell["pending"] += count
            cell["held_usd"] += reserved / 1e6
        elif basis == "ceiling":
            cell["ceiling_usd"] += (cost or 0) / 1e6
        else:
            cell["audio_usd" if group == "audio" else group + "s_usd"] += (cost or 0) / 1e6
            cell["total_usd"] += (cost or 0) / 1e6
        if state == "failed":
            cell["failed"] += count
    return {uid: [{"month": key, **{k: round(v, 6) for k, v in result[uid][key].items()}}
                  for key in months] for uid in users}


def budgets(db, user, now):
    tier, start, end = limits.window(db, user, now)
    policy = {**limits.POLICY[tier], "assistant": limits.ASSISTANT_POLICY[tier]}
    rows = {row.kind: row for row in db.query(MediaAllowance).filter_by(user_id=user.id, period_start=start)}
    buckets = []
    for kind, (units, attempts, budget) in policy.items():
        row = rows.get(kind)
        if row:
            used, tried, cost = row.used, row.attempts, row.committed_microusd
        else:
            used, tried, cost = limits.historical(db, user.id, kind, start, end)
        held = row.reserved_microusd if row else 0
        buckets.append(dict(kind=kind, included=units, used=used, attempts=tried, max_attempts=attempts,
                            reserved=row.reserved if row else 0, cap_usd=budget/1e6, held_usd=held/1e6,
                            committed_usd=cost/1e6, available_usd=max(0, budget-held-cost)/1e6))
    return {"tier": tier, "start": start.isoformat()+"Z", "end": end.isoformat()+"Z", "buckets": buckets}


def campaigns(db, user, months, now, post_numbers):
    """A campaign is the workspace's monthly strategy, independent of when it was billed.
    Never spread shared spend over posts proportionally or expose owner content.
    """
    a = MediaAttempt
    period = func.strftime("%Y-%m", a.created_at)
    rows = (db.query(a.workspace_id, a.campaign_month, a.post_uid, period, a.model, a.operation,
                     a.state, a.basis, func.sum(a.cost_microusd), func.sum(a.reserved_microusd), func.count(a.id),
                     func.sum(a.input_tokens), func.sum(a.output_tokens), func.sum(a.seconds))
            .filter(a.user_id == user.id, a.created_at >= datetime.strptime(months[-1], "%Y-%m"),
                    a.created_at <= now, or_(a.kind != "image", a.operation != "", a.state.in_(["reserved","unknown"])))
            .group_by(a.workspace_id, a.campaign_month, a.post_uid, period, a.model, a.operation, a.state, a.basis)
            .order_by(period.desc(), a.workspace_id, a.campaign_month.desc(), a.post_uid))
    groups = {}
    def add(workspace, campaign, uid, month, model, op, state, basis, cost, held, count, inputs=0, outputs=0, seconds=0):
        group = groups.setdefault((workspace, campaign), dict(workspace_id=workspace, campaign=campaign,
                                  total_usd=0., held_usd=0., ceiling_usd=0., items=[]))
        pending = state in {"reserved","unknown"}
        value = 0 if pending or basis == "ceiling" else cost
        hold = held if pending else 0
        ceiling = cost if basis == "ceiling" else 0
        for key, amount in (("total_usd", value), ("held_usd", hold), ("ceiling_usd", ceiling)):
            group[key] = round(group[key] + amount, 6)
        group["items"].append(dict(month=month, number=post_numbers.get((workspace, campaign, uid)),
                                   post_uid=uid, model=model, operation=op, state=state, basis=basis,
                                   input_tokens=inputs, output_tokens=outputs, seconds=seconds,
                                   calls=count, cost_usd=value, held_usd=hold, ceiling_usd=ceiling))

    for ws, campaign, uid, month, model, op, state, basis, cost, held, count, inputs, outputs, seconds in rows:
        add(ws, campaign, uid, month, model, op, state, basis, (cost or 0)/1e6, held/1e6, count, inputs, outputs, seconds)
    for table in (ModelUsage, ImageUsage):
        month = func.strftime("%Y-%m", table.created_at)
        cols = [table.business_id, month, table.model]
        if table is ImageUsage:
            cols.append(table.post_uid)
        history = (db.query(*cols, func.sum(table.est_cost_usd), func.count(table.id))
                   .join(Business, Business.id == table.business_id)
                   .filter(Business.user_id == user.id, table.attempt_id.is_(None),
                           table.created_at >= datetime.strptime(months[-1], "%Y-%m"), table.created_at <= now)
                   .group_by(*cols))
        for ws, key, model, *post, cost, count in history:
            add(ws, "", post[0] if post else "", key, model, "legacy", "legacy", "estimate", round(cost or 0,6), 0, count)
    return list(groups.values())
