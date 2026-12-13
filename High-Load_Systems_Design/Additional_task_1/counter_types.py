"""Тип значення IMap "counters".

GenericMapStore зберігає значення мапи як Compact-запис з типом, що дорівнює
назві мапи ("counters"), і полями = колонками таблиці (тут одна: counter BIGINT).
Щоб Python-клієнт міг читати й писати такі значення, реєструємо Compact-серіалізатор
з тим самим type name і полем counter типу int64.
"""
from hazelcast.serialization.api import CompactSerializer


class Counter:
    def __init__(self, counter):
        self.counter = counter

    def __repr__(self):
        return f"Counter({self.counter})"


class CounterSerializer(CompactSerializer):
    def read(self, reader):
        return Counter(reader.read_int64("counter"))

    def write(self, writer, obj):
        writer.write_int64("counter", obj.counter)

    def get_type_name(self):
        return "counters"

    def get_class(self):
        return Counter
