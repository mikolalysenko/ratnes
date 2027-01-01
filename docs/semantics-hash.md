# What the hashes compute

`crates/hash` holds the three hashes that the emulator and its searches use, and nothing else. It takes
bytes and depends on no other crate. SHA-256 and MD5 name files: `.rnm` headers carry both, FM2 headers
carry MD5, and frame hashes are SHA-256. MurmurHash3 names states in the tables of a search.

| Function | What is proved, for every input | Written from |
|---|---|---|
| `sha256::sha256` | The result is `sha256_digest` of the bytes ([specs/Sha256.antt](../crates/hash/specs/Sha256.antt)) | FIPS 180-4 |
| `md5::md5` | The result is `md5_digest` of the bytes ([specs/Md5.antt](../crates/hash/specs/Md5.antt)) | RFC 1321 |
| `murmur3::murmurhash3_x64_128` | The result is `murmur_hash` of the bytes and the seed ([specs/Murmur3.antt](../crates/hash/specs/Murmur3.antt)) | Austin Appleby's `MurmurHash3.cpp` |
| `murmur3::hash128` | The same with seed 0 | |

[specs/Blocks.antt](../crates/hash/specs/Blocks.antt) has what SHA-256 and MD5 share: a message with its
padding, taken block by block. The contracts of `update` and `finish` say what each of them does to the
blocks taken in and the bytes held, so they hold however a message is cut into pieces.

[proofs/Examples.antt](../crates/hash/proofs/Examples.antt) has the prover compute published digests from
the specifications: three for SHA-256, the seven of RFC 1321 for MD5, and three for MurmurHash3. They
check that the specifications were copied without a slip.

Nothing here says that a hash is hard to collide. MD5 is there for FM2's sake and never for security, and
two states can share a MurmurHash3 name, which is why `SeenTable` compares the whole keys.

A digest as hexadecimal text is part of the movie formats, so `to_hex` and `from_hex` are in
`crates/movie` ([semantics-movie.md](semantics-movie.md)).
