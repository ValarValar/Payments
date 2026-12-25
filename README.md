# Payments

Асинхронный процессинг платежей на FastAPI, PostgreSQL и RabbitMQ (FastStream).

## Запуск

Скопируйте `.env.example` в `.env` и запустите Docker Compose из корня проекта.

```sh
docker compose up -d --build --wait
```

API применяет миграции Alembic при запуске. По умолчанию [Swagger UI](http://localhost:8000/docs) доступен на порту 8000, [RabbitMQ Management](http://localhost:15672) — на 15672. Логин и пароль брокера задаются в `.env`.

## Пример

Замените `webhook_url` адресом своего HTTP-обработчика, доступным из контейнера consumer. В примерах используется ключ из `.env.example`.

```sh
curl -i http://localhost:8000/api/v1/payments \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: local-test-key' \
  -H 'Idempotency-Key: order-42' \
  -d '{"amount":"125.50","currency":"RUB","description":"Заказ 42","metadata":{"order":42},"webhook_url":"https://example.org/hook"}'
```

API вернёт `202 Accepted` с `payment_id`, `status` и `created_at`. Подставьте полученный UUID вместо `<payment_id>`.

```sh
curl 'http://localhost:8000/api/v1/payments/<payment_id>' -H 'X-API-Key: local-test-key'
```

Повтор с тем же ключом и данными возвращает существующий платёж. Изменение данных при том же ключе даёт `409 Conflict`.

Платёж и событие outbox сохраняются одной транзакцией. Фоновая задача API публикует событие в `payments.new`. Через 2–5 секунд эмулятор возвращает `succeeded` (90%) или `failed` (10%). В обоих случаях consumer отправляет результат POST-запросом на `webhook_url`.

При ошибке webhook или временной недоступности БД предусмотрены три попытки с паузами 2 и 4 секунды. После третьей ошибки сообщение попадает в `payments.dlq`. Повторная доставка пропускает уже обработанный платёж. Если получатель принял webhook, но ответ потерялся, уведомление может прийти повторно. Возможное улучшение — стабильный `event_id` для дедупликации на стороне получателя.

## Тесты

Запустите из корня проекта после старта контейнеров.

```sh
docker compose run --rm --no-deps -v ./tests:/app/tests:ro api python -m unittest -v
```

Тесты используют временные схемы PostgreSQL и отдельные очереди RabbitMQ.
