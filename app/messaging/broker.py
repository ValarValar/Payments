from faststream.rabbit import Channel, QueueType, RabbitBroker, RabbitExchange, RabbitQueue
from faststream.security import SASLPlaintext

from app.config import settings

NEW_MESSAGE_MAX_ATTEMPTS = 3
INITIAL_RETRY_DELAY = 2
RETRY_DELAYS = [INITIAL_RETRY_DELAY * 2**i for i in range(NEW_MESSAGE_MAX_ATTEMPTS - 1)]

payments_exchange = RabbitExchange("payments", durable=True)
dead_letter_exchange = RabbitExchange("payments.dlx", durable=True)
dead_letter_queue = RabbitQueue("payments.dlq", durable=True)
retry_exchange = RabbitExchange("payments.retry", durable=True)
retry_queues = tuple(
    RabbitQueue(
        f"payments.retry.{delay}",
        queue_type=QueueType.QUORUM,
        durable=True,
        arguments={
            "x-message-ttl": delay * 1000,
            "x-dead-letter-exchange": payments_exchange.name,
            "x-dead-letter-routing-key": "payments.new",
            "x-dead-letter-strategy": "at-least-once",
            "x-overflow": "reject-publish",
        },
    )
    for delay in RETRY_DELAYS
)
payments_queue = RabbitQueue(
    "payments.new",
    durable=True,
    arguments={
        "x-dead-letter-exchange": dead_letter_exchange.name,
        "x-dead-letter-routing-key": dead_letter_queue.name,
    },
)


def create_broker() -> RabbitBroker:
    return RabbitBroker(
        host=settings.rabbitmq_host,
        port=settings.rabbitmq_port,
        security=SASLPlaintext(settings.rabbitmq_user, settings.rabbitmq_password),
        default_channel=Channel(publisher_confirms=True, on_return_raises=True),
        timeout=5,
    )


async def declare_topology(broker: RabbitBroker) -> None:
    for exchange, queue in (
        (dead_letter_exchange, dead_letter_queue),
        (payments_exchange, payments_queue),
        *((retry_exchange, queue) for queue in retry_queues),
    ):
        declared_exchange = await broker.declare_exchange(exchange)
        declared_queue = await broker.declare_queue(queue)
        await declared_queue.bind(declared_exchange, routing_key=queue.name)
