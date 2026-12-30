## engines.parts.to_schema()


[table](Node.table.md#sverify.Node.table) cast to [schema](Node.schema.md#sverify.Node.schema): every cast of rows to a source's or a view's schema.


Usage

``` python
engines.parts.to_schema(
    table,
    schema,
)
```


An engine marks the fields of a NULL struct NULL too, and Arrow's cast then refuses a field that the schema says is NOT NULL (#6614). Such a field has no value, so it stays unmarked here, as pyarrow builds it. A NULL in a NOT NULL field of a struct that is there still raises `pa.ArrowInvalid`.
