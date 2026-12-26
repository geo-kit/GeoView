"""Wording of the GeoAgent chat, in English and in Russian.

``--ru`` (parsed in src/config.py into ``CHAT_LANG``) picks ``RU``; without it the
chat is English.

Both dictionaries are looked up by the same keys: a missing translation raises a
KeyError on the spot instead of silently falling back to the other language.
"""

from .config import CHAT_LANG

EN = {
    # Tool call -> the line shown in the chat while it runs. Anything not listed
    # passes silently; the agent narrates it in its own reply.
    "tool_notices": {
        "run_simulation_in_geoview":
            "Starting JutulDarcy. The first run may take a few minutes.",
        "load_model_in_geoview": "Loading the model in GeoView…",
        "prepare_optimization_in_geoview": "Filling in the optimization form…",
        "run_forecast":
            "Starting the forecast. The first JutulDarcy run may take a few minutes.",
    },

    # ── Panel chrome ──
    "empty_state": "Ask a question about the loaded model.",
    "send": "Send message",
    "chats": "Chats",
    "new_chat": "New chat",
    "pro_link": "For custom calculations, try",
    "pro_tasks": (
        "Describe what you need in chat and approve the run. "
        "The agent runs the calculation for you and shows you the results."
    ),
    "input_placeholder": "Type a message…",
    "input_placeholder_edit": "Correct the value and press Enter…",
    "input_placeholder_respond": "Tell the agent what to do differently…",

    # ── Approval card ──
    "approval_headline": "GeoAgent asks for confirmation",
    "approval_hint": "You can keep chatting if you reject the request.",
    "approval_reject": "Reject",
    "approval_accept": "Allow",
    "approval_pending": "Waiting for your approval.",
    "approval_edited": "Edited and approved: {value}",
    "approval_answer": "Reply to the agent: {value}",
    "approval_accepted": "✓ Approved.",
    "approval_rejected": "✗ Rejected.",

    # ── System lines ──
    "no_sdk": (
        "⚠ Chat unavailable: the langgraph-sdk package is not installed "
        "(pip install langgraph-sdk)."
    ),
    "send_failed": "⚠ Could not reach the agent: {error}",
    "resume_failed": "⚠ Could not resume the agent: {error}",
    "states_no_model": (
        "⚠ The results are ready. Load the model in GeoView to view them."
    ),
    "states_applied": "Results opened in 3D.",
    "load_no_path": "⚠ The agent did not say which model to open.",
    "load_busy": "⚠ A model is loading. Try again when it finishes.",
    "load_started": "Opening the model: {path}",
    "simulate_no_model": "⚠ Cannot simulate: no model is loaded in GeoView.",
    "simulate_busy": "⚠ A simulation is already running. Wait for it to finish.",
    "simulate_started": (
        "The results will open in 3D."
    ),
    "opt_missing": "⚠ The optimization parameters are missing fields: {fields}",
    "opt_filled": (
        "Review the optimization settings and select Optimize."
    ),
    "result_failed": "Simulation failed.",
    "result_unknown": "⚠ Unknown result type: {type}",
    # ── Requests and reconnects ──
    "stop": "Stop",
    "connecting": "Connecting to the agent…",
    "waiting_model": "Waiting for the model…",
    "working": "Agent working…",
    "recovering": "Checking request status…",
    "disconnected": "Lost connection to the agent. The request status is unknown.",
    "stopping": "Stopping…",
    "retry": "Retry",
    "timeout": "The model did not respond in time.",
    "no_answer": "The agent returned no text.",
    "agent_error": "Agent request failed. {error}",
    "check_tools": "Check the results before repeating an action.",
    "stop_failed": "Could not confirm the stop: {error}",
    "stopped": "Request stopped.",
    "reconnected_check": "Connection restored. Check the result before repeating the request.",
    "server_restarted": "The server restarted. The next message starts a new conversation.",
    "reconnected_approval": "Reconnected. Waiting for your approval.",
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
}

RU = {
    "tool_notices": {
        "run_simulation_in_geoview":
            "Запускаю JutulDarcy. Первый расчёт может занять несколько минут.",
        "load_model_in_geoview": "Загружаю модель в GeoView…",
        "prepare_optimization_in_geoview": "Заполняю форму оптимизации…",
        "run_forecast":
            "Запускаю прогноз. Первый расчёт в JutulDarcy может занять несколько минут.",
    },

    # ── Panel chrome ──
    "empty_state": "Задайте вопрос о загруженной модели.",
    "send": "Отправить сообщение",
    "chats": "Чаты",
    "new_chat": "Новый чат",
    "pro_link": "Если нужен нестандартный расчёт, попробуйте",
    "pro_tasks": (
        "Опишите задачу в чате и подтвердите запуск. "
        "Дальше агент сам выполнит расчёт и покажет результат."
    ),
    "input_placeholder": "Напишите сообщение…",
    "input_placeholder_edit": "Исправьте значение и нажмите Enter…",
    "input_placeholder_respond": "Напишите агенту, что сделать иначе…",

    # ── Approval card ──
    "approval_headline": "GeoAgent просит подтверждение",
    "approval_hint": "После отказа можно продолжить диалог.",
    "approval_reject": "Отклонить",
    "approval_accept": "Разрешить",
    "approval_pending": "Нужно ваше подтверждение.",
    "approval_edited": "Исправлено и подтверждено: {value}",
    "approval_answer": "Ответ агенту: {value}",
    "approval_accepted": "✓ Подтверждено.",
    "approval_rejected": "✗ Отклонено.",

    # ── System lines ──
    "no_sdk": (
        "⚠ Чат недоступен: не установлен пакет langgraph-sdk "
        "(pip install langgraph-sdk)."
    ),
    "send_failed": "⚠ Не удалось связаться с агентом: {error}",
    "resume_failed": "⚠ Не удалось продолжить работу агента: {error}",
    "states_no_model": (
        "⚠ Расчёт готов. Загрузите модель в GeoView, чтобы увидеть результаты."
    ),
    "states_applied": "Результат расчёта открыт в 3D.",
    "load_no_path": "⚠ Агент не указал, какую модель открыть.",
    "load_busy": "⚠ Дождитесь загрузки модели и повторите запрос.",
    "load_started": "Открываю модель: {path}",
    "simulate_no_model": "⚠ Расчёт невозможен: в GeoView не загружена модель.",
    "simulate_busy": "⚠ Расчёт уже идёт. Дождитесь его завершения.",
    "simulate_started": (
        "Результат расчёта появится во вкладке 3D."
    ),
    "opt_missing": "⚠ В параметрах оптимизации не хватает полей: {fields}",
    "opt_filled": (
        "Проверьте параметры оптимизации и нажмите Optimize."
    ),
    "result_failed": "Ошибка расчёта.",
    "result_unknown": "⚠ Неизвестный тип результата: {type}",
    # ── Requests and reconnects ──
    "stop": "Остановить",
    "connecting": "Подключение к агенту…",
    "waiting_model": "Жду ответа модели…",
    "working": "Агент работает…",
    "recovering": "Проверяю состояние запроса…",
    "disconnected": "Связь с агентом потеряна. Статус запроса неизвестен.",
    "stopping": "Останавливаю…",
    "retry": "Повторить запрос",
    "timeout": "Модель не ответила вовремя.",
    "no_answer": "Агент не вернул текст ответа.",
    "agent_error": "Запрос завершился с ошибкой. {error}",
    "check_tools": "Перед повтором проверьте, какие действия уже выполнены.",
    "stop_failed": "Не удалось подтвердить остановку: {error}",
    "stopped": "Работа остановлена.",
    "reconnected_check": "Связь восстановлена. Проверьте результат перед повтором запроса.",
    "server_restarted": "Сервер перезапущен. Следующее сообщение начнёт новый диалог.",
    "reconnected_approval": "Связь восстановлена. Нужно ваше подтверждение.",
    "reconnected_status": "Связь восстановлена. Статус запроса: {status}.",
    "approval_other_thread": "Подтверждение относится к другому диалогу.",
    "workflow_started": "Запускаю сценарий «{title}»…",
    "states_other_model": "⚠ Расчёт относится к другой модели и не был применён.",
    "states_invalid": "⚠ Результат расчёта не прошёл проверку и не был применён.",
    "pointer_invalid": "⚠ Опубликованный результат агента имеет неверный формат.",

    # ── Optimization approval card ──
    "opt_headline": "Подтвердите постановку оптимизации",
    "opt_model_changed": "Модель сменилась. Запросите новый предпросмотр оптимизации.",
    "opt_confirmed": "✓ Параметры оптимизации подтверждены.",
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
}

# Bound once at import: the language is a launch flag, not a runtime setting.
TEXT = RU if CHAT_LANG == "ru" else EN
