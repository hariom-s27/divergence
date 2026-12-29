"""
llm_call.py  --  the single place DIVERGENCE talks to a model.

FEATHERLESS ONLY.  Anthropic is reachable but never by accident (D44).

    set FEATHERLESS_API_KEY in your shell.  Never in a file in this repo.

Why "only": D35 says the eval runs on open weights and the Claude rupee
figure is a metered deployment estimate. An automatic fallback to Anthropic
would mean a shell missing one env var silently produces a Claude-generated
row in a results table labelled "open models". Nothing would crash. Nothing
would look wrong. That is a Class 3 failure inside our own harness, in the
exact shape the project exists to catch — so the fallback is gone. Running on
Claude now requires typing DIVERGENCE_PROVIDER=anthropic on purpose.

Design note (D41): node 5 (adversarial) must run on a DIFFERENT model family
from the resolvers, or "an independent check" is a model agreeing with
itself. Resolvers are Qwen; the adversary is Mistral. If you override the
model ids, KEEP THEM IN DIFFERENT FAMILIES — check_llm.py warns if you don't.

Design note (D43): every meta-llama/* id 403s on this account
(model_gated_needs_oauth — a HuggingFace licence gate Featherless passes
through). available_on_current_plan is TRUE for those models; the gate is one
layer further out and the catalogue does not signal it. Only a real call
finds it. Hence Mistral in the adversarial slot.
"""

import json
import os
import re
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import replay_cache  # noqa: E402


class LLMError(RuntimeError):
    pass


class GatedModelError(LLMError):
    """The model exists and is on your plan, but a licence gate blocks it."""


# ----------------------------------------------------------------------
# Providers
# ----------------------------------------------------------------------
# Override any slot WITHOUT editing this file:
#     DIVERGENCE_MODEL_SMALL / _LARGE / _ADVERSARIAL

PROVIDERS = {
    "featherless": {
        "env": "FEATHERLESS_API_KEY",
        "base_url": "https://api.featherless.ai/v1",
        "models": {
            "small":       "Qwen/Qwen2.5-7B-Instruct",
            "large":       "Qwen/Qwen2.5-72B-Instruct",
            # D43: NOT meta-llama/* — every one of them 403s on this account.
            "adversarial": "mistralai/Mistral-Large-Instruct-2411",
        },
        "kind": "openai",
    },
    "anthropic": {
        "env": "ANTHROPIC_API_KEY",
        "base_url": None,
        "models": {
            "small":       "claude-haiku-4-5-20251001",
            "large":       "claude-sonnet-5",
            "adversarial": "claude-opus-5",
        },
        "kind": "anthropic",
    },
}

DEFAULT_PROVIDER = "featherless"


def temperature():
    """evaluation-design.md: 'Temperature | default, not zero — that is how a
    real user runs it.' Five runs at temperature 0 measure one point five
    times. The scored eval must never run at temperature 0.

    D52: this used to default to 0.0 unless DIVERGENCE_TEMPERATURE was set
    explicitly -- a setting that must be actively remembered every session
    is a setting that gets forgotten, and it was: every run across Blocks
    A through E1 the same night this was already fixed once (D45) ran at
    temperature 0 again, silently, because nobody typed the env var that
    session. The default is now inverted: the model's own default
    temperature is what you get for free. DEV/self-test work that
    actually wants reproducibility must opt IN with DIVERGENCE_DEV=1,
    not opt out of a bug that recurs by default. Explicit, per-run, and
    recorded in provenance()."""
    if os.environ.get("DIVERGENCE_DEV", "").strip() == "1":
        return 0.0          # explicit opt-in only: reproducible dev/self-test runs
    t = os.environ.get("DIVERGENCE_TEMPERATURE", "").strip()
    if t == "":
        return None          # send no temperature -- the model's own default
    if t.lower() in ("default", "none", "model"):
        return None
    return float(t)

# Model ids known to accept image_url blocks. Used by node1_extract.py to
# refuse a photographed invoice rather than send an image to a text-only
# model, which either errors or — worse — ignores it and invents the facts.
VISION_MODELS = {
    "Qwen/Qwen2.5-VL-3B-Instruct",
    "Qwen/Qwen2.5-VL-7B-Instruct",
    "Qwen/Qwen2.5-VL-32B-Instruct",
    "Qwen/Qwen2.5-VL-72B-Instruct",
    "Qwen/Qwen3-VL-30B-A3B-Instruct",
    "Qwen/Qwen3-VL-235B-A22B-Thinking",
}

_ENV_OVERRIDE = {
    "small":       "DIVERGENCE_MODEL_SMALL",
    "large":       "DIVERGENCE_MODEL_LARGE",
    "adversarial": "DIVERGENCE_MODEL_ADVERSARIAL",
}


def provider_name():
    """Featherless, unless you deliberately asked for something else.

    There is no fallback. A missing FEATHERLESS_API_KEY is an error, not a
    reason to quietly use Claude."""
    forced = os.environ.get("DIVERGENCE_PROVIDER", "").strip().lower()
    prov = forced or DEFAULT_PROVIDER

    if prov not in PROVIDERS:
        raise LLMError(
            "DIVERGENCE_PROVIDER=%r is not a provider. Use one of: %s"
            % (forced, ", ".join(sorted(PROVIDERS)))
        )

    if not os.environ.get(PROVIDERS[prov]["env"]):
        if prov == DEFAULT_PROVIDER:
            raise LLMError(
                "FEATHERLESS_API_KEY is not set in this shell.\n"
                "  Set FEATHERLESS_API_KEY once as a Windows user environment\n"
                "  variable via System Properties -> Environment Variables;\n"
                "  never type it into a command. Check with\n"
                "  [bool]$env:FEATHERLESS_API_KEY in a new shell.\n"
                "The key never goes in a file in this repo.\n"
                "\n"
                "This does NOT fall back to Anthropic on purpose (D44): a run\n"
                "that silently switched provider would put a Claude-generated\n"
                "row in a results table labelled 'open models'."
            )
        raise LLMError(
            "DIVERGENCE_PROVIDER=%s but %s is not set in this shell."
            % (prov, PROVIDERS[prov]["env"])
        )

    return prov


def provider_display():
    """Same as provider_name(), except safe to call in replay mode
    (D63) -- every node's own CLI main() prints this before doing
    anything else, which would otherwise crash replay mode (no API key)
    before a single cache lookup ever happened."""
    if replay_cache.is_replay_mode():
        return "replay"
    return provider_name()


def model_display(model_key):
    """Same as model_id(), safe to call in replay mode (D63)."""
    if replay_cache.is_replay_mode():
        return "replay"
    return model_id(model_key)


def model_id(model_key, prov=None):
    prov = prov or provider_name()
    override = os.environ.get(_ENV_OVERRIDE.get(model_key, ""), "").strip()
    if override:
        return override
    try:
        return PROVIDERS[prov]["models"][model_key]
    except KeyError:
        raise LLMError(
            "Unknown model_key %r. Known: %s"
            % (model_key, ", ".join(sorted(PROVIDERS[prov]["models"])))
        )


def is_vision_model(model_key_or_id):
    """True if this slot resolves to a model that can read an image."""
    mid = model_key_or_id
    if mid in _ENV_OVERRIDE:
        mid = model_id(mid)
    if mid in VISION_MODELS:
        return True
    return bool(re.search(r"(?i)(-VL-|vision)", mid))


# ----------------------------------------------------------------------
# Clients
# ----------------------------------------------------------------------

_CLIENT = {}


def client(prov=None):
    prov = prov or provider_name()
    if prov in _CLIENT:
        return _CLIENT[prov]

    key = os.environ.get(PROVIDERS[prov]["env"])
    if not key:
        raise LLMError("%s is not set." % PROVIDERS[prov]["env"])

    if PROVIDERS[prov]["kind"] == "openai":
        try:
            from openai import OpenAI
        except ImportError:
            raise LLMError("pip install openai")
        c = OpenAI(api_key=key, base_url=PROVIDERS[prov]["base_url"])
    else:
        try:
            import anthropic
        except ImportError:
            raise LLMError("pip install anthropic")
        c = anthropic.Anthropic(api_key=key)

    _CLIENT[prov] = c
    return c


# ----------------------------------------------------------------------
# Provenance  --  what actually ran, folded into every record's _meta.llm
# ----------------------------------------------------------------------

_CALLS = []


def _median(values):
    """D73: standard median (even-length lists average the two middle
    values). No numpy/statistics-module dependency drama -- this project
    is standard-library only throughout, and a handful of samples per
    node doesn't need more than this."""
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0


def provenance():
    by_node = {}
    wall_ms_samples = {}
    for c in _CALLS:
        row = by_node.setdefault(c["node"], {"model": c["model"], "calls": 0,
                                             "in_tokens": 0, "out_tokens": 0,
                                             "retries": 0, "elapsed_s": 0.0,
                                             "replayed": c.get("replayed", False),
                                             "json_repairs": 0, "response_format_popped": 0,
                                             "response_format_not_applicable": 0})
        row["calls"] += 1
        row["in_tokens"] += c["in_tokens"]
        row["out_tokens"] += c["out_tokens"]
        row["retries"] += c["retries"]
        row["elapsed_s"] += c.get("elapsed_s", 0.0)  # D64: real wall-clock per node,
        row["elapsed_s"] = round(row["elapsed_s"], 3)  # not cost_model.py's modelled estimate
        # D72: OR, not overwrite -- a node called more than once (retries
        # aside; this is about a node genuinely invoked twice) with mixed
        # replay/live status should show as replayed, not silently hide it
        # behind whichever call happened to update the row last.
        row["replayed"] = row["replayed"] or c.get("replayed", False)
        # S8/D76: json_repairs counts calls where the relaxed parser had to
        # strip a fence or brace-match around prose (repair_method !=
        # "direct"). response_format_popped counts calls where the
        # provider actively rejected response_format=json_object (a real
        # error, caught and retried without it) -- distinct from
        # response_format_not_applicable, which counts calls on a
        # provider "kind" that never attempts response_format at all
        # (the Anthropic path). A call can be response_format_sent=True
        # AND json_repaired=True at the same time -- the provider accepted
        # the kwarg without erroring, yet the response still needed
        # repair, which is itself evidence toward "silent no-op" that
        # capability_probe.py's controlled A/B (S8/D68) tests for directly.
        if c.get("json_repaired"):
            row["json_repairs"] += 1
        rfs = c.get("response_format_sent")
        if rfs is False:
            row["response_format_popped"] += 1
        elif rfs is None:
            row["response_format_not_applicable"] += 1
        # D73: a list, not a running sum -- p50/max need every individual
        # sample, not just the total. Trivial (p50 == max == the one value)
        # within a single pipeline run, since each node is normally called
        # once; only becomes meaningful across multiple runs sharing one
        # process without reset_provenance() between them (run_all_cases.py).
        wall_ms_samples.setdefault(c["node"], []).append(c.get("wall_ms", 0.0))

    for node, samples in wall_ms_samples.items():
        by_node[node]["total_wall_ms"] = round(sum(samples), 1)
        by_node[node]["p50_wall_ms"] = round(_median(samples), 1)
        by_node[node]["max_wall_ms"] = round(max(samples), 1)

    # D63: replay mode has no API key, so provider_name()/model_id() (both
    # require one) cannot be called here unconditionally -- every node
    # calls provenance() right after call_json(), so this would otherwise
    # crash replay mode immediately after the first cache hit.
    if replay_cache.is_replay_mode():
        provider, models = "replay", {"small": "replay", "large": "replay", "adversarial": "replay"}
    else:
        provider, models = provider_name(), {k: model_id(k) for k in ("small", "large", "adversarial")}

    return {
        "provider": provider,
        "models": models,
        "by_node": by_node,
        "total_calls": len(_CALLS),
        "total_in_tokens": sum(c["in_tokens"] for c in _CALLS),
        "total_out_tokens": sum(c["out_tokens"] for c in _CALLS),
        # S8/D76: real, per-call signals about whether response_format=
        # json_object actually did anything, counted across every call in
        # THIS run (see llm_call.py --self-test and DECISION-D76.md for
        # the real numbers this produced against the replay-cache's own
        # historical entries -- pre-D76 entries read as
        # response_format_not_applicable, disclosed as "not recorded", not
        # silently folded into either count).
        "json_repair_events": sum(1 for c in _CALLS if c.get("json_repaired")),
        "response_format_popped_events": sum(1 for c in _CALLS if c.get("response_format_sent") is False),
        "response_format_not_recorded_events": sum(1 for c in _CALLS if c.get("response_format_sent") is None),
        "replayed": any(c.get("replayed", False) for c in _CALLS),  # D72: true if ANY
        # call in this run was served from the cache -- so a replayed run can
        # never look like a fresh one, at a glance, without reading by_node.
        "temperature": ("0 (DIVERGENCE_DEV=1)" if os.environ.get("DIVERGENCE_DEV", "").strip() == "1"
                         else (os.environ.get("DIVERGENCE_TEMPERATURE", "").strip() or "default (model's own)")),
        "seed": (os.environ.get("DIVERGENCE_SEED", "").strip() or "not set"),  # D72
        "seed_note": ("Featherless's own docs, /v1/chat/completions: \"Random seed for "
                      "generation. (Not reliable, as we use multiple servers).\" Sent "
                      "through anyway when set, for whatever weak effect it has. This "
                      "project's actual reproducibility comes from the replay cache "
                      "(replay_cache.py, DIVERGENCE_REPLAY=1) and the frozen, hashed "
                      "corpus (corpus_hash.py) -- never from this. See README.md, "
                      "'Reproducibility'."),
        "note": ("Figures above are the MEASURED run on this provider. Any "
                 "Claude rupee-per-record figure quoted elsewhere is a metered "
                 "deployment estimate, not this run."),
    }


def reset_provenance():
    _CALLS.clear()


# ----------------------------------------------------------------------
# JSON extraction  --  open models fence, preamble, and trail
# ----------------------------------------------------------------------

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def _extract_json_verbose(text):
    """Same relaxed parser as always, now returning (obj, method) instead
    of just obj -- S8/D76: which repair step actually succeeded is the
    signal `call_json()` needs to count a JSON-repair event per node into
    provenance(), not just that ONE of the three eventually worked.
    method is one of "direct" (plain json.loads, no repair needed),
    "fenced" (inside a ```json ... ``` block), or "brace_matched" (the
    bracket-depth fallback -- prose before/after the object, no fence)."""
    if text is None:
        raise ValueError("empty response")
    t = text.strip()

    try:
        return json.loads(t), "direct"
    except Exception:
        pass

    m = _FENCE.search(t)
    if m:
        try:
            return json.loads(m.group(1).strip()), "fenced"
        except Exception:
            t = m.group(1).strip()

    for opener, closer in (("{", "}"), ("[", "]")):
        start = t.find(opener)
        if start == -1:
            continue
        depth, in_str, esc = 0, False, False
        for i in range(start, len(t)):
            ch = t[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(t[start:i + 1]), "brace_matched"
                    except Exception:
                        break
    raise ValueError("no parseable JSON object in response")


def _extract_json(text):
    """Kept as the plain obj-or-raise shape -- everything that only ever
    needed the parsed object (try_parse_json) is unaffected by S8/D76's
    method tracking below."""
    obj, _method = _extract_json_verbose(text)
    return obj


def try_parse_json(text):
    """Public, side-effect-free wrapper around _extract_json.

    S8/D68: capability_probe.py needs to know whether a raw response
    would satisfy the pipeline's own relaxed parser (fence-stripping,
    brace-matching -- not just strict json.loads), without pulling in
    any of call_json's retry-and-repair loop. Returns the parsed object,
    or None if the pipeline's own parser would also reject it."""
    try:
        return _extract_json(text)
    except ValueError:
        return None


# ----------------------------------------------------------------------
# Retry policy  --  retry what can succeed, fail fast on what cannot
# ----------------------------------------------------------------------
# Retrying a 403 three times is three wasted calls and a slower, more
# confusing error. Only transient statuses get another attempt.

RETRYABLE = {408, 409, 425, 429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3
BACKOFF = 2.0


def _status_of(e):
    s = getattr(e, "status_code", None)
    if s is None:
        s = getattr(getattr(e, "response", None), "status_code", None)
    if s is None:
        m = re.search(r"\b(4\d\d|5\d\d)\b", str(e))
        s = int(m.group(1)) if m else None
    return s


def _classify(e, model):
    """Return (retryable: bool, wrapped_error_or_None)."""
    text = str(e)
    if "model_gated_needs_oauth" in text or "This model is gated" in text:
        return False, GatedModelError(
            "%s is licence-gated on this Featherless account (403).\n"
            "  Every meta-llama/* id behaves this way — see DECISION-D43.md.\n"
            "  Fix it on featherless.ai (connect a HuggingFace account that has\n"
            "  accepted the licence), or point the slot at an ungated model:\n"
            "    $env:DIVERGENCE_MODEL_ADVERSARIAL = \"mistralai/Mistral-Large-Instruct-2411\""
            % model
        )
    status = _status_of(e)
    if status in RETRYABLE:
        return True, None
    if status is not None:
        return False, None
    return True, None          # unknown/transport -> worth one more go


_LAST_RESPONSE_MODEL = None   # P03: the response's own `model` field, last live call


def _raw_call(prov, model, system, messages, max_tokens, json_mode):
    """Returns (text, in_tokens, out_tokens, seed_used, response_format_sent).

    response_format_sent (S8/D76): True if the request that actually
    produced `text` still carried response_format={"type":"json_object"};
    False if it was attempted and popped after the provider rejected it
    outright (the except branch below); None if this call never attempts
    response_format at all (the Anthropic path -- a different API shape,
    not a rejection). None is deliberately not the same claim as False:
    False means "we asked and were refused," None means "we never asked
    here." Featherless's own documented /v1/chat/completions parameter
    list (checked directly against the live API reference, not assumed)
    does not name response_format at all -- so on Featherless specifically,
    a `True` here is NOT proof the parameter did anything; it only proves
    the provider didn't error on it, which is consistent with either
    "honoured" or "silently ignored." capability_probe.py's own controlled
    A/B (S8/D68) is what actually distinguishes those two; this field is
    the passive, every-real-call signal, not a replacement for that probe."""
    global _LAST_RESPONSE_MODEL
    c = client(prov)

    if PROVIDERS[prov]["kind"] == "openai":
        kwargs = dict(
            model=model,
            messages=[{"role": "system", "content": system}] + messages,
            max_tokens=max_tokens,
        )
        _t = temperature()
        if _t is not None:
            kwargs["temperature"] = _t
        # D72: Featherless's own docs, /v1/chat/completions, quoted verbatim,
        # not paraphrased -- "Random seed for generation. (Not reliable, as
        # we use multiple servers)." Sent through anyway, for whatever weak
        # effect it has, but this project's actual reproducibility comes
        # from the replay cache and the frozen, hashed corpus
        # (corpus_hash.py), never from this. See provenance()'s own
        # "seed_note" and README.md's "Reproducibility" section.
        seed_env = os.environ.get("DIVERGENCE_SEED")
        seed_used = int(seed_env) if seed_env else None
        if seed_used is not None:
            kwargs["seed"] = seed_used
        response_format_sent = False
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
            response_format_sent = True
        try:
            r = c.chat.completions.create(**kwargs)
        except Exception as e:
            if json_mode and ("response_format" in str(e) or "json" in str(e).lower()):
                kwargs.pop("response_format", None)
                response_format_sent = False
                r = c.chat.completions.create(**kwargs)
            else:
                raise
        text = r.choices[0].message.content
        _LAST_RESPONSE_MODEL = getattr(r, "model", None)
        u = getattr(r, "usage", None)
        return (text, getattr(u, "prompt_tokens", 0) or 0,
                getattr(u, "completion_tokens", 0) or 0, seed_used, response_format_sent)

    # Anthropic's Messages API has no seed parameter at all -- always None
    # here, not a gap, a different API shape. Same reasoning for
    # response_format_sent: this path never attempts it, so None, not False.
    anthropic_kwargs = dict(model=model, system=system, messages=messages, max_tokens=max_tokens)
    _t = temperature()
    if _t is not None:
        anthropic_kwargs["temperature"] = _t
    r = c.messages.create(**anthropic_kwargs)
    text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    return text, r.usage.input_tokens, r.usage.output_tokens, None, None


def call_json(system, user_content, model_key, max_tokens=4096, node_name="node",
              cache_key_system=None, cache_key_content=None):
    """Ask for JSON. Get JSON, or raise LLMError.

    Signature additive — every existing caller works unchanged; only
    node1_extract.py actually passes the two cache_key_* overrides.

    D63: DIVERGENCE_REPLAY=1 makes this reproducible without an API key.
    A hit returns the cached response with no network call at all -- not
    a mock, a real response this exact (node, system, input) triple
    actually produced before. A miss raises LLMError naming exactly what
    is missing, rather than silently falling through to a real call
    (which would defeat the point of replay mode) or fabricating a
    plausible-looking response (which would be worse than either).
    D72 widened the cache key to also cover model_key/temperature/
    max_tokens (previously only node/system/user -- a live model or
    temperature change could silently replay a response generated under
    different settings) and made a replay hit restore the ORIGINAL call's
    real provenance (model, tokens, wall-clock, seed) instead of the
    zeroed stand-in this used to fabricate, with every _CALLS entry now
    carrying an explicit `replayed` bool either way.

    cache_key_system / cache_key_content: what to hash for the cache key,
    when it must differ from what's actually sent. Exists for exactly one
    reason -- node1's nonce spotlighting (D62) puts a fresh,
    cryptographically random per-call nonce inside BOTH the system prompt
    (the spotlighting instruction names it) and the user content (the
    document is wrapped in it), on purpose: a predictable nonce is a
    forgeable one, which defeats the whole point of spotlighting. Hashing
    either nonce-bearing text directly would mean the SAME document never
    produces the SAME cache key twice, so replay would never hit.
    node1_extract.py passes nonce-normalised versions of both here
    instead, while the real random nonce still goes into the request
    that's actually sent to the model."""
    key_system = cache_key_system if cache_key_system is not None else system
    key_content = cache_key_content if cache_key_content is not None else user_content
    _t = temperature()

    if replay_cache.is_replay_mode():
        # Deliberately does not call provider_name()/model_id() anywhere on
        # this path -- both require an API key, and requiring one here
        # would defeat the entire point of replay mode. model_key (the
        # slot name, e.g. "small") is part of the lookup key (D72); the
        # fully-resolved provider/model id is not computed here at all.
        entry = replay_cache.load(node_name, key_system, key_content,
                                   model_key=model_key, temperature=_t, max_tokens=max_tokens)
        if entry is None:
            key = replay_cache._key(node_name, key_system, key_content,
                                     model_key=model_key, temperature=_t, max_tokens=max_tokens)
            raise LLMError(
                f"[{node_name}] DIVERGENCE_REPLAY=1 but no cached response for this "
                f"exact request (key {key[:16]}...). Replay only reproduces requests "
                f"that have actually been made and recorded before -- unset "
                f"DIVERGENCE_REPLAY to make a real call (needs an API key), or run "
                f"build_replay_cache.py if you expected this one to be seeded."
            )
        # D72: restores the ORIGINAL live call's own real provenance (model,
        # tokens, wall-clock, seed) from the cache entry, rather than the
        # zeroed stand-in this used to fabricate for every replayed call --
        # `replayed: True` makes it impossible to mistake for a fresh one
        # even though the other fields now look like real measurements,
        # because they ARE real measurements, just from an earlier call.
        _CALLS.append({
            "node": node_name, "model": entry.get("model") or model_key,
            "provider": entry.get("provider") or "replay",
            "in_tokens": entry.get("in_tokens", 0), "out_tokens": entry.get("out_tokens", 0),
            "retries": entry.get("retries", 0), "elapsed_s": entry.get("elapsed_s", 0.0),
            "wall_ms": entry.get("elapsed_s", 0.0) * 1000,  # D73: derived from the
            # same stored elapsed_s, not a second independently-cached field --
            # one real number, two units, not two numbers that could drift apart.
            "seed": entry.get("seed"), "replayed": True,
            # S8/D76: entry.get() correctly returns None for any cache entry
            # saved before this field existed -- "not recorded", not a
            # fabricated "direct"/True that this replayed call never earned.
            "response_format_sent": entry.get("response_format_sent"),
            "json_repair_method": entry.get("json_repair_method"),
            "json_repaired": entry.get("json_repair_method") not in (None, "direct"),
        })
        return entry["response"]

    prov = provider_name()
    model = model_id(model_key, prov)
    messages = [{"role": "user", "content": user_content}]
    retries = 0
    last_text = None
    last_err = None
    # D73: perf_counter(), not time.time() -- the correct tool for measuring
    # an INTERVAL (monotonic, immune to system clock adjustments happening
    # mid-call); time.time() answers "what time is it", perf_counter()
    # answers "how long did this take", which is the actual question here.
    started = time.perf_counter()

    seed_used = None
    response_format_sent = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            text, tin, tout, seed_used, response_format_sent = _raw_call(
                prov, model, system, messages, max_tokens, json_mode=True)
        except Exception as e:
            retryable, wrapped = _classify(e, model)
            if wrapped is not None:
                raise wrapped
            last_err = e
            if not retryable:
                raise LLMError("[%s] %s/%s: %s" % (node_name, prov, model, e))
            if attempt == MAX_ATTEMPTS:
                raise LLMError("[%s] %s/%s transport failure after %d attempts: %s"
                               % (node_name, prov, model, attempt, e))
            retries += 1
            time.sleep(BACKOFF * attempt)
            continue

        last_text = text
        try:
            obj, repair_method = _extract_json_verbose(text)
        except ValueError as e:
            last_err = e
            if attempt == MAX_ATTEMPTS:
                break
            retries += 1
            messages = [
                {"role": "user", "content": user_content},
                {"role": "assistant", "content": (text or "")[:2000]},
                {"role": "user", "content":
                    "That was not valid JSON. Reply with the JSON object only. "
                    "No prose before it, no prose after it, no markdown fence."},
            ]
            continue

        delta = time.perf_counter() - started
        elapsed = round(delta, 3)
        # S8/D76: repair_method != "direct" means the pipeline's relaxed
        # parser had to strip a fence or brace-match around prose to get
        # here -- a real, per-call signal about json_object's actual
        # effect, not the same claim as response_format_sent (which only
        # says the provider didn't reject the kwarg outright).
        _CALLS.append({"node": node_name, "model": model, "provider": prov,
                       "in_tokens": tin, "out_tokens": tout, "retries": retries,
                       "elapsed_s": elapsed, "wall_ms": round(delta * 1000, 1),
                       "seed": seed_used, "replayed": False,
                       "response_model": _LAST_RESPONSE_MODEL,
                       "response_format_sent": response_format_sent,
                       "json_repair_method": repair_method,
                       "json_repaired": repair_method != "direct"})
        try:
            replay_cache.save(node_name, key_system, key_content, obj, source="live",
                              model_key=model_key, temperature=_t, max_tokens=max_tokens,
                              provider=prov, model=model, in_tokens=tin, out_tokens=tout,
                              retries=retries, elapsed_s=elapsed, seed=seed_used,
                              response_format_sent=response_format_sent,
                              json_repair_method=repair_method)
        except Exception:
            pass  # recording must never be able to fail a real, successful call
        return obj

    raise LLMError(
        "[%s] %s/%s returned unparseable JSON after %d attempts (%s).\n"
        "--- last 500 chars ---\n%s"
        % (node_name, prov, model, MAX_ATTEMPTS, last_err, (last_text or "")[-500:])
    )


# ----------------------------------------------------------------------
# Text calls (P11b Part C — D79 amendment, 29 December 2026)
# ----------------------------------------------------------------------
# Kept completely separate from PROVIDERS and call_json() so the old
# pipeline stays Featherless-only and untouched (D44).

TEXT_PROVIDERS = {
    "azure": {
        "key_env": "DIVERGENCE_AZURE_KEY",
        "endpoint_env": "DIVERGENCE_AZURE_ENDPOINT",
    },
}

_TEXT_FORBIDDEN_ENV = (
    "DIVERGENCE_TEMPERATURE",
    "DIVERGENCE_SEED",
    "DIVERGENCE_DEV",
    "DIVERGENCE_PROVIDER",
)
_TEXT_MAX_ATTEMPTS = 5
_TEXT_RETRY_WAITS = (5, 10, 20, 40)
_TEXT_TIMEOUT_S = 300
_AZURE_HOST_SUFFIXES = (".openai.azure.com", ".services.ai.azure.com")
_FROZEN_DIR_NAMES = ("replay_cache", "runs", "corpus")
_TEXT_RESULT_KEYS = (
    "text",
    "finish_reason",
    "model_requested",
    "model_returned",
    "reasoning_effort",
    "max_tokens",
    "in_tokens",
    "out_tokens",
    "reasoning_tokens",
    "system_fingerprint",
    "called_at",
    "elapsed_s",
    "attempts",
    "reasoning_text",
    "cached",
    "block_label",
    "flagged",
)

_BLOCK_LABEL_RE = re.compile(r"\blabel\s+(['\"])([A-Za-z0-9 _-]{1,60})\1", re.IGNORECASE)


def _check_text_cache_dir(cache_dir):
    from pathlib import Path

    target = Path(cache_dir).resolve()
    here = Path(__file__).resolve().parent
    for name in _FROZEN_DIR_NAMES:
        frozen = (here / name).resolve()
        if target == frozen or frozen in target.parents:
            raise LLMError(
                "Refusing cache_dir inside frozen directory divergence/%s: %s"
                % (name, target)
            )
    return target


def _text_cache_key(provider, model, messages, max_tokens, reasoning_effort):
    import hashlib

    payload = json.dumps(
        {
            "provider": provider,
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "reasoning_effort": reasoning_effort,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _validate_azure_endpoint(endpoint):
    from urllib.parse import urlparse

    addr = (endpoint or "").strip()
    if not addr:
        raise LLMError("DIVERGENCE_AZURE_ENDPOINT is not set.")
    parsed = urlparse(addr)
    if parsed.scheme.lower() != "https":
        raise LLMError("DIVERGENCE_AZURE_ENDPOINT must use https.")
    if parsed.username is not None or parsed.password is not None:
        raise LLMError("DIVERGENCE_AZURE_ENDPOINT must not contain userinfo.")
    if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
        raise LLMError("DIVERGENCE_AZURE_ENDPOINT must be a bare host URL (trailing '/' allowed).")
    host = (parsed.hostname or "").lower()
    if not any(host.endswith(suf) and len(host) > len(suf) for suf in _AZURE_HOST_SUFFIXES):
        raise LLMError(
            "DIVERGENCE_AZURE_ENDPOINT host must end with %s."
            % " or ".join(_AZURE_HOST_SUFFIXES)
        )
    return addr.rstrip("/") + "/openai/v1/"


def _text_status_of(exc):
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status


def _is_content_filter_error(exc, status):
    if status != 400:
        return False
    if getattr(exc, "code", None) == "content_filter":
        return True
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        if body.get("code") == "content_filter":
            return True
        inner = body.get("error")
        if isinstance(inner, dict) and inner.get("code") == "content_filter":
            return True
        choices = body.get("choices")
        if isinstance(choices, list) and any(
            isinstance(ch, dict) and ch.get("finish_reason") == "content_filter"
            for ch in choices
        ):
            return True
    return False


def _label_from_message(msg):
    if not isinstance(msg, str):
        return None
    match = _BLOCK_LABEL_RE.search(msg)
    if not match:
        return None
    label = match.group(2).strip()
    return label or None


def _filtered_categories(mapping):
    if not isinstance(mapping, dict):
        return []
    return sorted(
        name
        for name, info in mapping.items()
        if name != "error" and isinstance(info, dict) and info.get("filtered") is True
    )


def _flagged_categories(cfr):
    if not isinstance(cfr, dict):
        return []
    return sorted(
        name
        for name, info in cfr.items()
        if name != "error"
        and isinstance(info, dict)
        and info.get("detected") is True
        and info.get("filtered") is not True
    )


def _blocked_choice_cfr(body):
    if not isinstance(body, dict):
        return None
    choices = body.get("choices")
    if not isinstance(choices, list):
        return None
    for ch in choices:
        if isinstance(ch, dict) and ch.get("finish_reason") == "content_filter":
            cfr = ch.get("content_filter_results")
            if isinstance(cfr, dict):
                return cfr
    return None


def _extract_block_label(choice_cfr=None, body=None, exc_text=None):
    messages = []
    has_body_msg = False
    if isinstance(choice_cfr, dict):
        cfr_err = choice_cfr.get("error")
        if isinstance(cfr_err, dict) and isinstance(cfr_err.get("message"), str):
            messages.append(cfr_err["message"])
            has_body_msg = True
    if isinstance(body, dict):
        body_err = body.get("error")
        if isinstance(body_err, dict) and isinstance(body_err.get("message"), str):
            messages.append(body_err["message"])
            has_body_msg = True
        if isinstance(body.get("message"), str):
            messages.append(body["message"])
            has_body_msg = True
    if not has_body_msg and isinstance(exc_text, str):
        messages.append(exc_text)
    for msg in messages:
        label = _label_from_message(msg)
        if label:
            return label

    cats = _filtered_categories(choice_cfr)
    if cats:
        return ",".join(cats)
    if isinstance(body, dict):
        for container in (body.get("error"), body):
            if not isinstance(container, dict):
                continue
            inner = container.get("innererror")
            if not isinstance(inner, dict):
                continue
            cats = _filtered_categories(inner.get("content_filter_result"))
            if cats:
                return ",".join(cats)
    return "unknown"


def _is_text_retryable(exc, status):
    if status in RETRYABLE:
        return True
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    for cls in type(exc).__mro__:
        if cls.__name__ in ("APIConnectionError", "APITimeoutError"):
            return True
    return False


def _redact_secret(message, secret):
    if secret:
        return str(message).replace(secret, "***")
    return str(message)


def _load_text_cache(cache_path):
    try:
        raw = cache_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise LLMError("Damaged cache file %s: %s" % (cache_path.name, exc)) from None
    if not isinstance(data, dict):
        raise LLMError("Damaged cache file %s: root must be a JSON object" % cache_path.name)
    missing = [k for k in _TEXT_RESULT_KEYS if k not in data]
    if missing or "messages" not in data:
        raise LLMError(
            "Damaged cache file %s: missing keys %s"
            % (cache_path.name, ", ".join(missing + (["messages"] if "messages" not in data else [])))
        )
    result = {k: data[k] for k in _TEXT_RESULT_KEYS}
    result["cached"] = True
    return result


def _save_text_cache(cache_path, result, messages):
    import tempfile

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    record = dict(result)
    record["messages"] = messages
    payload = json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(cache_path.parent),
            prefix=".%s." % cache_path.stem,
            suffix=".tmp",
            delete=False,
            newline="\n",
        ) as stream:
            tmp_path = stream.name
            stream.write(payload)
            stream.flush()
        os.replace(tmp_path, str(cache_path))
    except Exception:
        if tmp_path is not None and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def _make_text_client(provider):
    cfg = TEXT_PROVIDERS[provider]
    raw_key = os.environ.get(cfg["key_env"], "")
    if not raw_key.strip():
        raise LLMError("%s is not set." % cfg["key_env"])
    base_url = _validate_azure_endpoint(os.environ.get(cfg["endpoint_env"], ""))
    try:
        import openai
    except ImportError:
        raise LLMError("pip install openai") from None
    c = openai.OpenAI(
        api_key=raw_key,
        base_url=base_url,
        max_retries=0,
        timeout=_TEXT_TIMEOUT_S,
    )
    return c, raw_key


def call_text(messages, *, provider, model, max_tokens, reasoning_effort,
              cache_dir, client=None, sleep=time.sleep):
    """Call a text-completion benchmark provider with caching and bounded retries."""
    from datetime import datetime, timezone

    for env_name in _TEXT_FORBIDDEN_ENV:
        if env_name in os.environ:
            raise LLMError(
                "call_text refuses to run while %s is set." % env_name
            )

    if provider not in TEXT_PROVIDERS:
        raise LLMError(
            "Unknown text provider %r. Known: %s"
            % (provider, ", ".join(sorted(TEXT_PROVIDERS)))
        )

    cache_root = _check_text_cache_dir(cache_dir)
    key = _text_cache_key(provider, model, messages, max_tokens, reasoning_effort)
    cache_path = cache_root / ("%s.json" % key)

    if cache_path.exists():
        return _load_text_cache(cache_path)

    if replay_cache.is_replay_mode():
        raise LLMError(
            "[%s] %s DIVERGENCE_REPLAY=1 but no cached response for key %s..."
            % (provider, model, key[:16])
        )

    cfg = TEXT_PROVIDERS[provider]
    if client is None:
        active_client, secret = _make_text_client(provider)
    else:
        active_client = client
        secret = os.environ.get(cfg["key_env"], "")

    started = time.perf_counter()
    for attempt in range(1, _TEXT_MAX_ATTEMPTS + 1):
        called_at = datetime.now(timezone.utc).isoformat()
        try:
            resp = active_client.chat.completions.create(
                model=model,
                messages=messages,
                max_completion_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
            )
        except Exception as exc:
            status = _text_status_of(exc)
            body = getattr(exc, "body", None)
            if _is_content_filter_error(exc, status):
                usage = body.get("usage") if isinstance(body, dict) else None
                in_tokens = (usage.get("prompt_tokens") or 0) if isinstance(usage, dict) else 0
                out_tokens = (usage.get("completion_tokens") or 0) if isinstance(usage, dict) else 0
                model_returned = body.get("model") if isinstance(body, dict) else None
                choice_cfr = _blocked_choice_cfr(body)
                block_label = _extract_block_label(
                    choice_cfr=choice_cfr, body=body, exc_text=str(exc)
                )
                result = {
                    "text": "",
                    "finish_reason": "content_filter",
                    "model_requested": model,
                    "model_returned": model_returned,
                    "reasoning_effort": reasoning_effort,
                    "max_tokens": max_tokens,
                    "in_tokens": in_tokens,
                    "out_tokens": out_tokens,
                    "reasoning_tokens": None,
                    "system_fingerprint": None,
                    "called_at": called_at,
                    "elapsed_s": round(time.perf_counter() - started, 3),
                    "attempts": attempt,
                    "reasoning_text": None,
                    "cached": False,
                    "block_label": block_label,
                    "flagged": [],
                }
                _save_text_cache(cache_path, result, messages)
                return result
            if not _is_text_retryable(exc, status) or attempt == _TEXT_MAX_ATTEMPTS:
                if isinstance(body, dict) and "choices" in body:
                    choices = body.get("choices")
                    if isinstance(choices, list):
                        reasons = [
                            ch.get("finish_reason") if isinstance(ch, dict) else None
                            for ch in choices
                        ]
                    else:
                        reasons = None
                    safe_msg = _redact_secret(
                        "provider=%s model=%s status=%s finish_reasons=%s"
                        % (provider, model, status, reasons),
                        secret,
                    )
                    raise LLMError(safe_msg) from None
                safe_msg = _redact_secret(exc, secret)
                raise LLMError(
                    "provider=%s model=%s status=%s: %s"
                    % (provider, model, status, safe_msg)
                ) from None
            sleep(_TEXT_RETRY_WAITS[attempt - 1])
            continue

        choice = resp.choices[0]
        finish_reason = getattr(choice, "finish_reason", None)
        choice_cfr = getattr(choice, "content_filter_results", None)
        msg_obj = choice.message
        if finish_reason == "content_filter":
            text = ""
            block_label = _extract_block_label(choice_cfr=choice_cfr)
            flagged = []
        else:
            content = getattr(msg_obj, "content", None)
            text = "" if content is None else content
            block_label = None
            flagged = _flagged_categories(choice_cfr)
        usage = getattr(resp, "usage", None)
        in_tokens = (getattr(usage, "prompt_tokens", None) or 0) if usage is not None else 0
        out_tokens = (getattr(usage, "completion_tokens", None) or 0) if usage is not None else 0
        details = getattr(usage, "completion_tokens_details", None) if usage is not None else None
        reasoning_tokens = getattr(details, "reasoning_tokens", None) if details is not None else None
        reasoning_text = getattr(msg_obj, "reasoning_content", None)
        if reasoning_text is None:
            reasoning_text = getattr(msg_obj, "reasoning", None)

        result = {
            "text": text,
            "finish_reason": finish_reason,
            "model_requested": model,
            "model_returned": getattr(resp, "model", None),
            "reasoning_effort": reasoning_effort,
            "max_tokens": max_tokens,
            "in_tokens": in_tokens,
            "out_tokens": out_tokens,
            "reasoning_tokens": reasoning_tokens,
            "system_fingerprint": getattr(resp, "system_fingerprint", None),
            "called_at": called_at,
            "elapsed_s": round(time.perf_counter() - started, 3),
            "attempts": attempt,
            "reasoning_text": reasoning_text,
            "cached": False,
            "block_label": block_label,
            "flagged": flagged,
        }
        _save_text_cache(cache_path, result, messages)
        return result


if __name__ == "__main__":
    print("provider :", provider_name())
    for k in ("small", "large", "adversarial"):
        mid = model_id(k)
        print("  %-12s %-42s %s" % (k, mid, "[vision]" if is_vision_model(mid) else ""))
