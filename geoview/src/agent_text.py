"""Wording of the GeoAgent chat, in English and in Russian.

``--ru`` (parsed in src/config.py into ``CHAT_LANG``) picks ``RU``; without it the
chat is English. "The chat" is everything the user reads in the panel plus the
context block prepended to every message, so the agent answers in the language the
panel speaks.

Both dictionaries are looked up by the same keys: a missing translation raises a
KeyError on the spot instead of silently falling back to the other language.
"""

from .config import CHAT_LANG

EN = {
    # Tool call -> the line shown in the chat while it runs. Anything not listed
    # passes silently; the agent narrates it in its own reply.
    "tool_notices": {
        "run_simulation_in_geoview":
            "🔧 Starting the JutulDarcy run — the first one may take a few minutes…",
        "load_model_in_geoview": "📂 Loading the model in GeoView…",
        "prepare_optimization_in_geoview": "📝 Filling in the optimization form…",
        # The pro agent computes in its own process instead of pressing GeoView's button.
        "simulate_reservoir_for_geoview":
            "🔧 Starting the JutulDarcy run — the first one may take a few minutes…",
        "run_forecast":
            "🔧 Starting the JutulDarcy forecast — the first one may take a few minutes…",
    },
    # arg key -> (plain-language headline, field label, render as a code block)
    "approval_args": {
        "Command": ("GeoAgent wants to run a terminal command", "Command", True),
        "Code": ("GeoAgent wants to run Julia code", "Code", True),
        "Filepath": ("GeoAgent wants to overwrite a file", "File", False),
        "Query": ("GeoAgent is refining a search query", "Query", False),
        "Plan": ("GeoAgent proposes a plan", "Plan", True),
    },

    # ── Panel chrome ──
    "fab_tooltip": "Chat with GeoAgent",
    "empty_state": "Ask the agent, or ask it to simulate the loaded model.",
    "input_placeholder": "Type a message…",
    "input_placeholder_edit": "Correct the value and press Enter…",
    "input_placeholder_respond": "Tell the agent what to do differently…",

    # ── Approval card ──
    "approval_headline": "GeoAgent asks for confirmation",
    "approval_hint": (
        "Rejecting does not end the conversation: the agent is told and offers "
        "something else."
    ),
    "approval_reject": "Reject",
    "approval_accept": "Allow",
    "approval_pending": "⏸ Your confirmation is required.",
    "approval_edited": "✏ Corrected and approved: {value}",
    "approval_answer": "💬 Reply to the agent: {value}",
    "approval_accepted": "✓ Approved.",
    "approval_rejected": "✗ Rejected.",

    # ── Model summary (the context block) ──
    "context_header": "[GeoView context]",
    "no_model": "No model is loaded.",
    "loaded_model": "Loaded model: {path}",
    "grid": "Grid: {nx}x{ny}x{nz}, {total} cells in total, {active} active",
    "phases": "Phases: {phases}",
    "dates": "Dates: from {start} to {last}, {steps} steps",
    "wells_named": "Wells: {count} ({names})",
    "wells_count": "Wells: {count}",
    "results_present": "Simulation results: available ({attributes})",
    "results_absent": "Simulation results: the model has not been simulated yet",
    "user_message": "User message: {text}",


    # ── System lines ──
    "no_sdk": (
        "⚠ Chat unavailable: the langgraph-sdk package is not installed "
        "(pip install langgraph-sdk)."
    ),
    "send_failed": "⚠ Could not reach the agent: {error}",
    "resume_failed": "⚠ Could not resume the agent: {error}",
    "states_no_model": (
        "⚠ The run is ready, but no model is loaded in GeoView — press Load first."
    ),
    "states_applied": "✓ The run was picked up in the 3D view tab.",
    "load_no_path": "⚠ The agent did not say which model to open.",
    "load_busy": "⚠ GeoView is already loading a model — request skipped.",
    "load_started": "📂 Opening the model: {path}",
    "simulate_no_model": "⚠ Cannot simulate: no model is loaded in GeoView.",
    "simulate_busy": "⚠ A run is already in progress — request skipped.",
    "simulate_started": (
        "▶ Starting the run — the result will appear in the 3D view tab."
    ),
    "opt_missing": "⚠ The optimization parameters are missing fields: {fields}",
    "opt_filled": (
        "📝 The optimization form is filled in — check the values and press Optimize."
    ),
    "result_failed": "Simulation failed.",
    "result_unknown": "⚠ Unknown result type: {type}",
    # ── Modes, stop, reconnect ──
    "mode_label": "Mode",
    "stop": "Stop",
    "new_dialogue": "New conversation · {mode}",
    "stop_pending": "Julia is still finishing; press Stop again.",
    "stop_failed": "Could not confirm the stop: {error}",
    "stopped": "⏹ Stopped. The next message starts a new conversation.",
    "reconnected_check": "Connection restored. Check the result before repeating the request.",
    "server_restarted": "The server restarted. The next message starts a new conversation.",
    "reconnected_approval": "⏸ Connection restored. Your confirmation is required.",
    "reconnected_status": "Connection restored. Request status: {status}.",
    "approval_other_thread": "This confirmation belongs to another conversation.",
    "workflow_started": "Starting the «{title}» workflow…",
    "states_other_model": "⚠ The run belongs to another model and was not applied.",
    "states_invalid": "⚠ The run failed validation and was not applied.",
    "pointer_invalid": "⚠ The agent published a result in the wrong format.",

    # ── Optimization approval card ──
    "opt_headline": "Confirm the optimization setup",
    "opt_model_changed": "The model changed. Ask for a new optimization preview.",
    "opt_confirmed": "✓ Optimization setup confirmed.",
    "opt_labels": {
        "model_name": "Model",
        "objective": "Objective",
        "method": "Method",
        "baseline": "Baseline",
        "well": "Well",
        "horizon_months": "Horizon, months",
        "lower_bhp_bar": "Lower BHP bound, bar",
        "upper_bhp_bar": "Upper BHP bound, bar",
        "forecast_evaluations": "Forecast limit",
        "bounds_bar": "BHP bounds by well, bar",
        "injection_rate_bounds_sm3_per_day": "Injection rate bounds, sm3/day",
        "production_oil_rate_bounds_sm3_per_day": "Oil rate bounds, sm3/day",
        "group_injection_limit": "Group injection limit, sm3/day",
        "objective_wells": "Wells whose production counts",
        "economics": "Economics",
        "max_iterations": "Iteration limit",
    },
    "opt_values": {
        "field_cumulative_oil": "Cumulative oil of the model",
        "group_cumulative_oil": "Cumulative oil of a well group",
        "well_cumulative_oil": "Cumulative oil of the selected well",
        "bhp_grid": "Comparison of three BHP values",
        "bhp_refine": "BHP comparison refined near the best case",
        "bhp_adjoint": "Gradient search of monthly controls (adjoint + L-BFGS)",
        "discounted_npv": "Discounted NPV",
        "continue_final_scheduled_controls": "Continue the current controls",
    },
    "npv_labels": {
        "currency": "Currency",
        "oil_price": "Oil price per sm3",
        "gas_price": "Gas price per sm3",
        "produced_water_cost": "Produced water handling cost per sm3",
        "water_injection_cost": "Water injection cost per sm3",
        "gas_injection_cost": "Gas injection cost per sm3",
        "discount_rate_percent": "Discount rate, % per year",
    },

    # ── Team progress lines ──
    "stage_notices": {
        "attempt": "🛠 Coder attempt {detail}",
        "grounding": "⚠ Unknown API {detail}",
        "scout_start": "🔎 Scout: looking up {detail}",
        "scout_done": "🔎 Scout: {detail}",
        "verify": "{detail}",
        "plan": "🧭 Plan: {detail}",
        "step": "🧩 Step {detail}",
        "cancelled": "⏹ Cancelled: {detail}",
        "ceiling": "📉 Context trimmed: {detail}",
        "recipe": "📜 Running recipe {detail}",
    },
}

RU = {
    "tool_notices": {
        "run_simulation_in_geoview":
            "🔧 Запускаю расчёт JutulDarcy — первый прогон может занять несколько минут…",
        "load_model_in_geoview": "📂 Загружаю модель в GeoView…",
        "prepare_optimization_in_geoview": "📝 Заполняю форму оптимизации…",
        "simulate_reservoir_for_geoview":
            "🔧 Запускаю расчёт JutulDarcy — первый прогон может занять несколько минут…",
        "run_forecast":
            "🔧 Запускаю прогноз JutulDarcy — первый прогон может занять несколько минут…",
    },
    "approval_args": {
        "Command": ("GeoAgent хочет выполнить команду в терминале", "Команда", True),
        "Code": ("GeoAgent хочет выполнить Julia-код", "Код", True),
        "Filepath": ("GeoAgent хочет перезаписать файл", "Файл", False),
        "Query": ("GeoAgent уточняет поисковый запрос", "Запрос", False),
        "Plan": ("GeoAgent предлагает план", "План", True),
    },

    # ── Panel chrome ──
    "fab_tooltip": "Чат с GeoAgent",
    "empty_state": "Спросите агента или попросите посчитать загруженную модель.",
    "input_placeholder": "Напишите сообщение…",
    "input_placeholder_edit": "Исправьте значение и нажмите Enter…",
    "input_placeholder_respond": "Напишите агенту, что сделать иначе…",

    # ── Approval card ──
    "approval_headline": "GeoAgent просит подтверждение",
    "approval_hint": (
        "Отклонение не прерывает диалог: агент узнает об отказе и предложит другое."
    ),
    "approval_reject": "Отклонить",
    "approval_accept": "Разрешить",
    "approval_pending": "⏸ Требуется ваше подтверждение.",
    "approval_edited": "✏ Исправлено и подтверждено: {value}",
    "approval_answer": "💬 Ответ агенту: {value}",
    "approval_accepted": "✓ Подтверждено.",
    "approval_rejected": "✗ Отклонено.",

    # ── Model summary (the context block) ──
    "context_header": "[Контекст GeoView]",
    "no_model": "Модель не загружена.",
    "loaded_model": "Загруженная модель: {path}",
    "grid": "Сетка: {nx}x{ny}x{nz}, ячеек всего {total}, активных {active}",
    "phases": "Фазы: {phases}",
    "dates": "Даты: с {start} по {last}, шагов {steps}",
    "wells_named": "Скважин: {count} ({names})",
    "wells_count": "Скважин: {count}",
    "results_present": "Результаты расчёта: есть ({attributes})",
    "results_absent": "Результаты расчёта: модель ещё не считалась",
    "user_message": "Сообщение пользователя: {text}",


    # ── System lines ──
    "no_sdk": (
        "⚠ Чат недоступен: не установлен пакет langgraph-sdk "
        "(pip install langgraph-sdk)."
    ),
    "send_failed": "⚠ Не удалось связаться с агентом: {error}",
    "resume_failed": "⚠ Не удалось продолжить работу агента: {error}",
    "states_no_model": (
        "⚠ Расчёт готов, но в GeoView не загружена модель — сначала нажмите Load."
    ),
    "states_applied": "✓ Расчёт подхватился во вкладке 3D view.",
    "load_no_path": "⚠ Агент не указал, какую модель открыть.",
    "load_busy": "⚠ GeoView уже загружает модель — запрос пропущен.",
    "load_started": "📂 Открываю модель: {path}",
    "simulate_no_model": "⚠ Расчёт невозможен: в GeoView не загружена модель.",
    "simulate_busy": "⚠ Расчёт уже идёт — запрос пропущен.",
    "simulate_started": (
        "▶ Запускаю расчёт — результат появится во вкладке 3D view."
    ),
    "opt_missing": "⚠ В параметрах оптимизации не хватает полей: {fields}",
    "opt_filled": (
        "📝 Форма оптимизации заполнена — проверьте значения и нажмите Optimize."
    ),
    "result_failed": "Ошибка расчёта.",
    "result_unknown": "⚠ Неизвестный тип результата: {type}",
    # ── Modes, stop, reconnect ──
    "mode_label": "Режим",
    "stop": "Остановить",
    "new_dialogue": "Новый диалог · {mode}",
    "stop_pending": "Julia ещё завершает работу; повторите остановку.",
    "stop_failed": "Не удалось подтвердить остановку: {error}",
    "stopped": "⏹ Работа остановлена. Следующее сообщение начнёт новый диалог.",
    "reconnected_check": "Связь восстановлена. Проверьте результат перед повтором запроса.",
    "server_restarted": "Сервер перезапущен. Следующее сообщение начнёт новый диалог.",
    "reconnected_approval": "⏸ Связь восстановлена. Требуется ваше подтверждение.",
    "reconnected_status": "Связь восстановлена. Статус запроса: {status}.",
    "approval_other_thread": "Подтверждение относится к другому диалогу.",
    "workflow_started": "Запускаю сценарий «{title}»…",
    "states_other_model": "⚠ Расчёт относится к другой модели и не был применён.",
    "states_invalid": "⚠ Результат расчёта не прошёл проверку и не был применён.",
    "pointer_invalid": "⚠ Опубликованный результат агента имеет неверный формат.",

    # ── Optimization approval card ──
    "opt_headline": "Подтвердите постановку оптимизации",
    "opt_model_changed": "Модель сменилась. Запросите новый предпросмотр оптимизации.",
    "opt_confirmed": "✓ Отправлено подтверждение постановки.",
    "opt_labels": {
        "model_name": "Модель",
        "objective": "Цель",
        "method": "Метод",
        "baseline": "Базовый сценарий",
        "well": "Скважина",
        "horizon_months": "Горизонт, мес.",
        "lower_bhp_bar": "Нижняя граница давления, бар",
        "upper_bhp_bar": "Верхняя граница давления, бар",
        "forecast_evaluations": "Лимит прогнозов",
        "bounds_bar": "Границы давления по скважинам, бар",
        "injection_rate_bounds_sm3_per_day": "Границы расхода закачки, ст. м³/сут",
        "production_oil_rate_bounds_sm3_per_day": "Границы дебита нефти, ст. м³/сут",
        "group_injection_limit": "Общий лимит закачки по группе, ст. м³/сут",
        "objective_wells": "Скважины, чья добыча учитывается",
        "economics": "Экономические параметры",
        "max_iterations": "Лимит итераций",
    },
    "opt_values": {
        "field_cumulative_oil": "Накопленная добыча нефти по модели",
        "group_cumulative_oil": "Накопленная добыча нефти по группе скважин",
        "well_cumulative_oil": "Накопленная добыча нефти по выбранной скважине",
        "bhp_grid": "Сравнение трёх забойных давлений",
        "bhp_refine": "Сравнение давлений с уточнением около лучшего варианта",
        "bhp_adjoint": "Градиентный поиск помесячных режимов (adjoint + L-BFGS)",
        "discounted_npv": "Дисконтированный NPV",
        "continue_final_scheduled_controls": "Продолжение текущих режимов",
    },
    "npv_labels": {
        "currency": "Валюта",
        "oil_price": "Цена нефти за ст. м³",
        "gas_price": "Цена газа за ст. м³",
        "produced_water_cost": "Стоимость обработки добытой воды за ст. м³",
        "water_injection_cost": "Стоимость закачки воды за ст. м³",
        "gas_injection_cost": "Стоимость закачки газа за ст. м³",
        "discount_rate_percent": "Ставка дисконтирования, % в год",
    },

    # ── Team progress lines ──
    "stage_notices": {
        "attempt": "🛠 Попытка кодера {detail}",
        "grounding": "⚠ Неизвестный API {detail}",
        "scout_start": "🔎 Скаут: ищу {detail}",
        "scout_done": "🔎 Скаут: {detail}",
        "verify": "{detail}",
        "plan": "🧭 План: {detail}",
        "step": "🧩 Шаг {detail}",
        "cancelled": "⏹ Отменено: {detail}",
        "ceiling": "📉 Контекст сокращён: {detail}",
        "recipe": "📜 Запускаю рецепт {detail}",
    },
}

# Bound once at import: the language is a launch flag, not a runtime setting.
TEXT = RU if CHAT_LANG == "ru" else EN
