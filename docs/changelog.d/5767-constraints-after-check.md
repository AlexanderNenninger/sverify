### A Delta sink keeps its constraints when it refuses a new one

Fixed: when a `DeltaSink`'s plan and guarantees changed and the new CHECK was one delta-rs would store as another condition, the sink dropped the table's old CHECKs and then refused the new one, so the refresh wrote no rows and the table had lost its constraints ([#5767](https://github.com/AlexanderNenninger/sverify/issues/5767)). The sink drops them only once it has accepted the new ones.
