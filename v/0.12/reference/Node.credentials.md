## Node.credentials()


The credentials a refresh of this node uses, by name, never a


Usage

``` python
Node.credentials()
```


value: for each table it reads or writes, which credential, for reading or writing, and whether the table lies inside what the credential may touch where that is known (`Storage(reads=, writes=)`). Upstream stored nodes' stages first.


## Returns


`list[CredentialUse]`  
One [sverify.io.CredentialUse](io.CredentialUse.md#sverify.io.CredentialUse) per table and credential.


## Examples

``` python
for use in node.credentials():
    print(use)   # reads orders (s3://lake/orders) with lake
```
