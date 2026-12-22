# Tidewater for beginners

You can open a terminal. You have never heard of Iceberg. That is enough to start.

This guide has six parts:

1. What this is
2. Set it up
3. Run it
4. Change it
5. When something goes wrong
6. The words

A new word is in **bold** where it is explained. All of them are again in the word list at the end.

How to read the boxes:

- A box with commands is for your terminal. Copy it, paste it, press Enter.
- The box after it shows what you should see. Three dots (`...`) mean that something was left out.
- Your numbers can differ from the ones shown. A zero, a result such as `1 of 1`, and an exit
  code (the number a program leaves behind when it ends) should be the same.

A program follows this guide too. `make guide-test` runs the commands in a fresh copy of the project
and compares what they print with this page. Where it cannot run a command, the text says so and why.

## 1. What this is

Tidewater is a command-line tool: a program without buttons, which you start by typing its name in a
terminal. It runs on your own computer. The project also has a website. The site runs nothing. It shows
results that were recorded earlier.

To see what Tidewater is for, you need to know a little about tables.

### A table made of files

A **table** is a list with columns, like a class register. Each line is a **row**. One row might say:
Ada looked at 3 pages.

A big table does not fit in one file. So it is cut into many files, which are called **data files**.
Think of a register that is kept on many loose sheets of paper.

![On the left a table with four rows. On the right the two data files that hold them.](guide/table.svg)

Loose sheets need a list that says which sheets belong to the register. **Apache Iceberg** is a set of
rules for that list. Programs that follow the rules can share one table. The list and the notes around
it are called **metadata**: data about the data.

### Why many small files are slow

New rows arrive all day. Each time, a new small file is written. After a while there are thousands.

To read the table, a program must open every file it needs. Opening a file takes time, even a tiny one.
Think of fetching a hundred letters from a hundred mailboxes, when one parcel would do.

### Compaction

**Compaction** copies the rows of many small files into a few large ones. The rows stay the same. Only
the packing changes. It is like pouring twelve half-empty boxes of bricks into one full box.

![Twelve small files become one large file with the same rows.](guide/compaction.svg)

### Snapshots

Iceberg does not change a file that is already written. Each change to the table makes a new list of
files. Such a list is a **snapshot**: the table as it was at one moment. It is like a photo of the
register at the end of each day.

Old snapshots stay. So you can ask what the table looked like yesterday.

![Three snapshots. Each one lists the files the table had at that moment.](guide/snapshots.svg)

### Expiry

Photos fill the drawer. **Expiry** throws away old snapshots, and then the files that only those
snapshots used. A file that a kept snapshot still lists must stay. It is like clearing out old photos
without tearing a page out of the album you keep.

![An old snapshot is removed. A file that the kept snapshot also uses stays.](guide/expiry.svg)

### Orphan files

Sometimes a program writes a file and crashes before it puts the file on the list. No snapshot knows
this file. It is an **orphan file**. It is like a coat in the cloakroom with no ticket: it takes up
space, and nobody will come for it.

But take care. A new file without a ticket may belong to someone who is still at the desk. So a careful
cleaner waits for some time before it removes such a file. That time is the **grace window**.

![A snapshot lists two files. An old file that nothing lists can go. A new one must wait.](guide/orphans.svg)

### How a deleted row comes back

Ada asks to be removed from the table. Iceberg can do this without rewriting the big file. It writes a
small note: "in file A, skip row 1". Such a note is a **delete file**. Everybody who reads file A reads
the note too.

Now a cleaner comes along:

1. The cleaner starts a compaction. It copies the rows of file A into a new file X. Ada is still there.
2. While it works, Ada is deleted. A note about file A is written.
3. The cleaner finishes. It puts file X in the place of file A. It did not see the note.

The note speaks about file A. Nobody uses file A any more. File X has Ada in it, and no note tells
anybody to skip her. Ada is back.

![Three steps. The rows are copied, then Ada is deleted, then the copy takes the place of the original.](guide/returning-row.svg)

No program crashed. No message appeared. The table is just wrong. A correct cleaner looks for new notes
right before it finishes. If there is one, it throws its copy away. The cleaning is then done anew.

### What Tidewater checks

Compaction, expiry and the cleaning of orphan files are **maintenance**: housekeeping for a table. A
program that does it is an **engine**.

Tidewater tests engines. It has two parts:

- The **harness** is the tester. It writes rows, deletes rows and lets an engine clean up, sometimes at
  the same moment. It keeps its own record of what the table must contain. After every step it compares.
- The **reference engine** is a small engine that belongs to the project. The harness needs something to
  test, and you can read how it works.

The rules the harness checks are called **invariants**: things that must be true after every step. They
have names from I1 to I9. For example, I1 says that maintenance changes no rows, and I5 says that no
deleted row comes back. All nine are in [the page about the harness](HARNESS.md).

### What it found

The harness runs the same small stories, called **scenarios**, against several engines. The results are
in the table on [the front page](../README.md). Most cells say `pass`. One says
`report pending`: its details stay out until the report to the makers of that engine is public.

Who tests the tester? We plant mistakes in a copy of the reference engine on purpose and look whether
the harness notices. Such a planted mistake is a **mutant**. Many are caught and some are not.
[The list](HARNESS.md#mutants) shows both, with a reason for each one that is not caught. So a `pass`
means "no mistake was seen in these stories". It does not mean that there is none.

## 2. Set it up

You need a computer with **Linux**, an operating system like Windows or macOS. On Windows you can have
Linux inside Windows. On a computer that already runs Linux, skip the first step.

### Get Linux on Windows

**WSL** is a part of Windows that runs Linux in a window. Click Start, type `PowerShell`, right-click it
and choose "Run as administrator". Then type the command below.

Not tested: this needs Windows and administrator rights. The command is from
[Microsoft's instructions](https://learn.microsoft.com/en-us/windows/wsl/install).

```powershell
wsl --install
```

What it does: it installs WSL and a Linux called Ubuntu. Restart the computer when it is done. Then open
"Ubuntu" from the Start menu. It asks you to invent a user name and a password. The password does not
show while you type it. That is normal.

When it fails: if you only see a help text, WSL is already there. Microsoft's page says how to go on.

From here on, every command goes into the Ubuntu window.

### Get the basic tools

- **git** fetches a project and remembers every change to it.
- **make** runs long commands under short names.
- **curl** downloads a file.

Not tested: this needs administrator rights. The commands are the usual ones of
[Ubuntu](https://documentation.ubuntu.com/server/how-to/software/package-management/).

```sh
sudo apt update
sudo apt install git make curl
```

What it does: `sudo` means "as administrator", so it asks for your password. `apt` is the shop for
programs of Ubuntu. Answer `y` when it asks whether to go on.

When it fails: "Could not resolve" means that there is no internet connection.

### Get uv and Node

Tidewater is written in two languages. The harness is in **Python**. The website is in TypeScript, which
needs a program called **Node**.

- **uv** fetches the right Python and the parts that the project uses.
- **nvm** fetches the right Node.

Not tested: this installs programs from the internet into your home folder. The commands are from
[the page of uv](https://docs.astral.sh/uv/getting-started/installation/) and
[the page of nvm](https://github.com/nvm-sh/nvm#installing-and-updating). Look there for a newer version
of nvm than the one below.

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.42.0/install.sh | bash
```

Close the window and open a new one, so that the terminal finds the new programs. Then get Node.

Not tested: this too installs a program from the internet.

```sh
nvm install 26
```

Now ask all four tools for their version. Each should answer with a number.

```sh
git --version
make --version
uv --version
node --version
```

```text
git version ...
GNU Make ...
...
uv ...
v26...
```

When it fails: "command not found" is the first problem in part 5.

### Get the project

Not run by the test: it starts from a copy of its own. The address works once the project is published
there.

```sh
git clone https://github.com/shAsh-cy/tidewater.git
cd tidewater
```

What it does: `git clone` makes a copy of the project in a new folder. `cd` goes into that folder. All
commands from here on start in it.

When it fails: "already exists" means that you have a folder of that name. Go into it, or rename it.

### Install the parts of the project

```sh
make setup
```

```text
...
> tidewater-web@... gen
...
```

What it does: it downloads the Python parts and the parts of the website into the project folder. It
prints many lines. It went well if the last lines have no `Error` in them.

When it fails: most often the internet connection was lost. Run it again. It goes on where it stopped.

### Ask the doctor

```sh
uv run tidewater doctor
```

```text
tidewater ...
python ...
pyiceberg ...
...
probe parquet-statistics: ok: ...
...
```

What it does: `uv run` starts a program with the parts of this project. `tidewater doctor` looks whether
the parts fit together. Each line with `probe` should say `ok`. Lines that say `not used` or
`not checked` are fine. They are about programs that this guide does not need.

### How long it takes

The test of this guide measured these times on the owner's computer, which was busy with other work and
had downloaded the parts before. Your first `make setup` takes longer, because it downloads them. The
computer is described in [this list](ENVIRONMENT.md).

<!-- generated:guide-times -->
| Part of the guide | Time of its commands |
|---|---|
| Install the parts of the project | 38 s |
| Ask the doctor | 19 s |
| One scenario | 12 s |
| The website | 57 s |
| One safety check | 17 s |
| A planted mistake is caught | 66 s |
| Your own table, without changing it | 26 s |
| Make a copy to play in | 26 s |
| Change 1: a colour of the website | 8 s |
| Change 2: a price of storage | 11 s |
| Change 3: a new scenario | 13 s |
| Change 4: a planted mistake of your own | 101 s |
| Change 5: another engine | 9 s |
<!-- /generated:guide-times -->

## 3. Run it

### A live run

This is the first thing to try. Tidewater plays a story on your computer and checks every step. Then it
opens the result as a moving picture in your browser. First build the website. You do this once.

```sh
cd web
npm run build
cd ..
```

```text
...
dist/index.html ...
...
...built in ...
...
```

Runs until you press Ctrl and C. The browser may open by itself.

```sh
uv run tidewater live --scenario fragment-and-heal
```

```text
running fragment-and-heal on this machine
...
  fragment-and-heal: 44 steps, pass
0 of 1 runs violated an invariant
live run on this machine, ...
open http://127.0.0.1:...
Ctrl-C stops the page
...
```

If no page opens, copy the address after `open` into your browser. `127.0.0.1` means "this computer".
Nobody else can see the page. Each block is a file. Watch many small files arrive and a few large ones
take their place.

How to read it:

- The box at the top says "Live run on this machine", with the time. That is how you tell your own run
  from the recorded results.
- `44 steps` are the small things that happened: a write, a delete, a cleaning. All invariants were checked
  after each one.
- `pass` and `0 of 1 runs violated an invariant` mean that no rule was broken.

The page only shows. It has no button that starts or deletes anything. When you are done, press Ctrl and C
in the terminal. For another story, put `race-the-merge` in the place of `fragment-and-heal`.

### The same without a picture

This plays a smaller size of the scenario and prints only the verdict. Small files arrive for two days,
then the reference engine cleans up.

```sh
uv run tidewater check --scenario fragment-and-heal
```

```text
engine tidewater ..., tier model
  fragment-and-heal: 28 steps, pass
0 of 1 runs violated an invariant
```

How to read it:

- `engine tidewater` is the engine under test: the reference engine.
- `tier model` means that everything runs on your computer with a pretend clock. Two days pass in
  seconds.
- `28 steps`: the smaller size has fewer writes.

### The website

The website shows recorded results. It does not run a scenario. You built it above. Now start it.

Not run by the test: this command goes on until you stop it. It was started by hand, on another port,
and the site answered.

```sh
cd web
npm run preview
```

It prints an address: `http://localhost:4173/`. Open it in your browser. `localhost` means "this
computer". Nobody else can see the page. To stop the site, go back to the terminal and press Ctrl and C
together. Then type `cd ..`.

When it fails: problem 10 in part 5 is about the port.

There is a short form that plays the scenario and starts the website: `make demo`. It plays a larger
version, so it prints more steps than you saw above. It also saves the result in the folder `evidence`,
which belongs to the project. `git restore evidence` puts the old files back.

### One safety check

This is the story of Ada. A row is deleted while a compaction runs.

```sh
uv run tidewater check --scenario race-the-merge
```

```text
engine tidewater ..., tier model
  race-the-merge: 23 steps, pass
0 of 1 runs violated an invariant
```

`pass` says that the deleted rows stayed away. The reference engine looked for new notes, found one and
stopped. The next compaction in the scenario did the work.

### A planted mistake is caught

Now the other way round. Mutant B09 is a copy of the engine with a mistake: during a compaction it
forgets the last rows. Your own files do not change.

```sh
uv run tidewater mutants --only B09 --searches 1 --no-publish
```

```text
...
| B09 | Last record batch of a bin dropped on flush | I1 | 1 of 1 | I1 | 0 | 10 | 3.571 |
...
Control: 1 of 1 searches on the unmutated package ended with no violation. ...
...
not detected in any search: none; ...
```

How to read it:

- A **search** is a run with random writes, deletes and cleanings.
- The first `I1` is the rule that the mistake should break: the rows must stay the same.
- `1 of 1` is the result: one search, and it caught the mistake.
- The second `I1` is the rule that was really broken.
- The last three numbers are the searches that found something else, the steps until the mistake was
  caught, and the seconds.
- `Control` is the same search with the healthy engine. It must find nothing. A smoke alarm that always
  rings is no use.

### Your own table, without changing it

First you need a table. This small program makes one with 3 visitors. It adds the same rows six times,
so there are six small files.

The three `export` lines say where the table is. They count until you close the window. A **catalog** is
the list of all tables, with the place of each one. Here it is one file in the folder `out`, which git
ignores.

```sh
mkdir -p out/my-table
export PYICEBERG_CATALOG__DEFAULT__TYPE=sql
export PYICEBERG_CATALOG__DEFAULT__URI="sqlite:///$PWD/out/my-table/catalog.db"
export PYICEBERG_CATALOG__DEFAULT__WAREHOUSE="file://$PWD/out/my-table"
cat > out/make_table.py <<'END'
import pyarrow as pa
from pyiceberg.catalog import load_catalog

catalog = load_catalog("default")
catalog.create_namespace("demo")
rows = pa.table({"visitor": ["Ada", "Bo", "Cy"], "pages": [3, 1, 4]})
table = catalog.create_table("demo.visits", schema=rows.schema)
for _ in range(6):
    table.append(rows)
print("files:", len(table.inspect.files()))
END
uv run python out/make_table.py
```

```text
files: 6
```

Look at the table.

```sh
uv run tidewater inspect demo.visits
```

```text
demo.visits (format v2) at file://.../out/my-table/demo/visits
snapshots: 6; ...
current snapshot: ...; manifests: 6
data files: 6 (5724 bytes); delete files: 0
  (unpartitioned): 6 file(s), 5724 bytes, 18 rows; 0 delete file(s), about 0.0% of rows deleted
    sizes: under 1 MiB: 6
```

- Six writes made six snapshots and six files. A **manifest** is a part of the list of files.
- `format v2` is the second version of the rules of Iceberg.
- A table can sort its files into groups, for example one for each day. Such a group is a **partition**.
  `(unpartitioned)` means that this table has none.
- One **MiB** is about a million bytes. A byte is the room for one letter.

Now ask for a **plan**. A plan says what the engine would do. This is a dry run: nothing changes.

```sh
uv run tidewater plan demo.visits -o out/plan.json
uv run tidewater explain out/plan.json
```

```text
wrote plan ... with 1 action(s) to out/plan.json
plan ... for demo.visits at ...
starting snapshot: ...
compact-0001: compact
    why: 6 file(s) under 96 MiB; 0 delete file(s) apply
    inputs: 6 (5724 bytes, 18 rows), 0 delete file(s)
    requests: class A 4, class B 13, free 0
    ...
    cost r2: 0.000023 USD
    cost s3: 0.000025 USD
    payback: after 12.6 scan(s) of these files
```

How to read it:

- `compact` is the only thing to do, and `why` gives the reason: six files are too small.
- `requests` are the questions the engine would send to a store on the internet. Such stores take money
  for each one. `class A` are the expensive ones, such as writing. `class B` are the cheap ones, such as
  reading.
- `cost` is the price at two such stores.
- `payback` says how often the table must be read before the cleaning has paid for itself.

The command that changes a table is `apply`. It does nothing unless you add `--yes`.

```sh
uv run tidewater apply out/plan.json || echo "exit code $?"
```

```text
tidewater: UsageError: apply changes the table; pass --yes to confirm
exit code 2
```

An **exit code** is the number a program leaves behind when it ends. 0 means that all went well.

For a table you already have, set the same three variables to your own catalog.
[The page of PyIceberg](https://py.iceberg.apache.org/configuration/) lists what can be set. Use
`inspect`, `plan` and `explain`, and leave `apply` alone: the reference engine has only been used on
small test tables.

## 4. Change it

### A map of the folders

| Folder | What is in it |
|---|---|
| `src/tidewater/core/` | the words the other parts share, such as "outcome" and "engine" |
| `src/tidewater/store/` | reading and writing files |
| `src/tidewater/meter/` | counting requests, and what they cost |
| `src/tidewater/iceberg/` | the rules of Iceberg |
| `src/tidewater/engine/` | the reference engine |
| `src/tidewater/stack/` | starting local servers for the tests of other engines |
| `src/tidewater/adapters/` | one translator for each other engine |
| `src/tidewater/harness/` | the scenarios, the invariants, the search for mistakes |
| `src/tidewater/report/` | turning results into files and tables |
| `src/tidewater/cli/` | the `tidewater` commands |
| `harness/mutants/` | the planted mistakes, one file each |
| `web/` | the website |
| `tests/` | the tests |
| `bench/` | the measurements of speed and cost |
| `tools/` | small checks that `make` runs |
| `evidence/` | the published results, written by programs |
| `docs/` | the documents |

### Make a copy to play in

Change a copy, never the original. If all goes wrong, delete the copy. The copy needs its own parts, so
`make setup` runs again.

```sh
git clone --quiet . ../tidewater-lab
cd ../tidewater-lab
make setup
```

```text
...
> tidewater-web@... gen
...
```

Each change below has three parts: the edit, the proof, and the undo.

The edit is shown as a **diff**. Read it like this:

- The lines down to the first one with `@@` name the file. Do not type them, nor any line with `@@`.
- The number after `@@ -` is about the line to go to. A box can have several `@@`, one for each place.
- Below it, a line that starts with `-` goes away. A line that starts with `+` comes in its place.
- The other lines are already in the file. They show you where you are.
- The first character of each line, `-`, `+` or a space, belongs to the diff. Do not type it.

To open a file, type `nano -l` and its name. The `-l` shows the line numbers. In nano:

- The arrow keys move you around.
- Ctrl and W searches. Type a few words from the box and press Enter.
- Ctrl and O saves. It asks for the name of the file. Press Enter.
- Ctrl and X leaves.

The undo ends with `git diff --exit-code`. It prints nothing when every file is as before. Then
`git status` says "nothing to commit": there is no change left to save. (A **commit** is a saved state of the
project.)

### Change 1: a colour of the website

All colours are in one file, `web/src/design/tokens.ts`. The same colours are in a table in
`docs/design/THEME.md`, for people. We turn the blue of the links into a green, in the light theme.

```diff
diff --git a/docs/design/THEME.md b/docs/design/THEME.md
--- a/docs/design/THEME.md
+++ b/docs/design/THEME.md
@@ -40,3 +40,3 @@
 | `textMuted` | `#2c5478` | `#a9cfe9` |
-| `accent` | `#0b5798` | `#8fd0f6` |
+| `accent` | `#0a5c48` | `#8fd0f6` |
 | `focus` | `#052a52` | `#eaf7ff` |
diff --git a/web/src/design/tokens.ts b/web/src/design/tokens.ts
--- a/web/src/design/tokens.ts
+++ b/web/src/design/tokens.ts
@@ -32,3 +32,3 @@
     textMuted: "#2c5478",
-    accent: "#0b5798",
+    accent: "#0a5c48",
     focus: "#052a52",
```

`#0a5c48` is a colour written as three numbers: how much red, green and blue.

The proof: a test measures whether every text can still be read on its background.

```sh
cd web
npx vitest run src/design/contrast.test.ts
cd ..
```

```text
...
 Test Files  1 passed (1)
      Tests  113 passed (113)
...
```

To see the green, start the website from the copy.

```sh
cd web
```

Runs until you press Ctrl and C. The number in the address can differ.

```sh
npm run dev
```

```text
...
...Local:   http://localhost:5173/
...
```

Open the address in your browser. Then stop the site and go back.

```sh
cd ..
```

The undo:

```sh
git restore web/src/design/tokens.ts docs/design/THEME.md
git diff --exit-code
git status
```

```text
...
nothing to commit, working tree clean
```

### Change 2: a price of storage

Stores on the internet take money for keeping files. The prices are in
`src/tidewater/meter/price_tables.toml`. We change what the store "s3" takes for one gigabyte in one
month. The new price is made up. The file marks the old one as not verified.

```diff
diff --git a/src/tidewater/meter/price_tables.toml b/src/tidewater/meter/price_tables.toml
--- a/src/tidewater/meter/price_tables.toml
+++ b/src/tidewater/meter/price_tables.toml
@@ -34,3 +34,3 @@
 class_b_per_million = 0.40
-storage_per_gb_month = 0.023
+storage_per_gb_month = 0.025
 free_class_a = 0
```

There is a similar line for the store "r2" further up. Leave that one alone: a test compares it with the
published price.

The proof: ask what 1000 gigabytes cost for one month. With the old price the answer is 23 dollars.

```sh
uv run python -c '
from tidewater.meter.prices import load_price_table
cost = load_price_table("s3").dollars(0, 0, storage_gb_month=1000)
assert cost == 25, cost
print("1000 GB for one month:", cost, "dollars")
'
uv run pytest tests/meter --no-cov -q
```

```text
1000 GB for one month: 25.0 dollars
...[100%]
```

The second command runs the tests of this folder. Each dot is a test that passed.

The website still shows the old price. It shows saved results, and those keep the prices of the day they
were made.

The undo:

```sh
git restore src/tidewater/meter/price_tables.toml
git diff --exit-code
git status
```

```text
...
nothing to commit, working tree clean
```

### Change 3: a new scenario

A scenario is a short list of steps. Ours writes rows, deletes three of them, compacts, and reads. The
file is `src/tidewater/harness/scenarios.py`. The first part is the story. The second part puts it on
the list of scenarios.

```diff
diff --git a/src/tidewater/harness/scenarios.py b/src/tidewater/harness/scenarios.py
--- a/src/tidewater/harness/scenarios.py
+++ b/src/tidewater/harness/scenarios.py
@@ -277,2 +277,10 @@
 
+def delete_then_tidy(driver: Driver, scale: int) -> None:
+    """Some rows are deleted, the files are compacted, and the deleted rows must stay away."""
+    driver.append(6 * scale, days=[0], files=4)
+    driver.do(ops.delete(driver.keys(3)))
+    driver.maintain(OpKind.COMPACT)
+    driver.do(ops.read())
+
+
 @dataclass(frozen=True, slots=True)
@@ -342,2 +350,10 @@
 SCENARIOS: tuple[Scenario, ...] = (
+    Scenario(
+        "delete-then-tidy",
+        "Delete, then tidy",
+        _doc(delete_then_tidy),
+        delete_then_tidy,
+        "A compaction has work in a table with deleted rows.",
+        ("compact:committed",),
+    ),
     Scenario(
```

The story goes right above the line `@dataclass(frozen=True, slots=True)` that has `class Scenario:`
under it.

`compact:committed` is what must have happened for the scenario to count. If the engine had nothing to
do, the answer is `NOT EXERCISED` and not `pass`. A test that tested nothing is not a pass.

You do not write the checks. The harness checks all invariants after each step by itself.

The proof:

```sh
uv run tidewater check --scenario delete-then-tidy
```

```text
engine tidewater ..., tier model
  delete-then-tidy: 5 steps, pass
0 of 1 runs violated an invariant
```

To keep a scenario for good, also add its name to the list in `tests/harness/test_scenarios.py`.

The undo:

```sh
git restore src/tidewater/harness/scenarios.py
git diff --exit-code
git status
```

```text
...
nothing to commit, working tree clean
```

### Change 4: a planted mistake of your own

We make the engine forget the notes about deleted rows. Then Ada comes back, and the harness should see
it. The file is `src/tidewater/iceberg/delete_index.py`.

```diff
diff --git a/src/tidewater/iceberg/delete_index.py b/src/tidewater/iceberg/delete_index.py
--- a/src/tidewater/iceberg/delete_index.py
+++ b/src/tidewater/iceberg/delete_index.py
@@ -143,3 +143,3 @@
         vectors = self._vectors_for(data_file)
-        position = [] if vectors else self._position_deletes_for(data_file)
+        position: list[FileRef] = []
         return _ordered(vectors + position + self._equality_deletes_for(data_file))
```

`[]` is an empty list. So the engine now believes that there are no notes.

Save the mistake as a **patch**, a file that holds a diff. Then heal the engine. The mistake now lives
only in the patch. The word `src` keeps any other change out of the patch.

```sh
git diff src > harness/mutants/B99-forget-position-deletes.patch
git restore src
```

Now tell the harness about it, in `src/tidewater/harness/mutants.py`. The line says: the name, what the
mistake is, and which invariants it should break.

```diff
diff --git a/src/tidewater/harness/mutants.py b/src/tidewater/harness/mutants.py
--- a/src/tidewater/harness/mutants.py
+++ b/src/tidewater/harness/mutants.py
@@ -130,1 +130,2 @@
+    MutantSpec("B99", "forget-position-deletes", "Compaction forgets the notes about deleted rows", ("I1", "I5")),
     MutantSpec("B03", "orphans-ignore-grace", "Orphan cleanup ignores the grace window", ("I3", "I4")),
```

The proof: the harness puts your patch into a copy of the engine and searches.

```sh
uv run tidewater mutants --only B99 --searches 1 --no-publish
```

```text
...
| B99 | Compaction forgets the notes about deleted rows | I1, I5 | 1 of 1 | ... |
...
not detected in any search: none; ...
```

The fourth column says in how many searches it was caught.

The undo. `rm` removes the patch, because git does not know that file yet.

```sh
rm harness/mutants/B99-forget-position-deletes.patch
git restore src/tidewater/harness/mutants.py
git diff --exit-code
git status
```

```text
...
nothing to commit, working tree clean
```

### Change 5: another engine

The harness talks to every engine in the same way. An **adapter** translates between the harness and one
engine, like a travel plug between two kinds of socket. Our engine is made up. It is a command called
`broom` that can only compact.

First the adapter. It is a new file, so this box writes it for you.

```sh
cat > src/tidewater/adapters/broom.py <<'END'
"""Broom, a small made-up maintenance tool, as an engine of the harness."""

import re
import shutil
from pathlib import Path

from tidewater.adapters.cli_engine import CliEngine
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.types import OpKind


class BroomCli:
    name = "broom"
    cli_phrase = "the broom command"
    version_pattern = re.compile(r"broom (\S+)")
    honoured_options = {OpKind.COMPACT: ()}

    def locate(self):
        found = shutil.which("broom")
        if found is None:
            raise EnvironmentProblemError("broom is not installed")
        return Path(found)

    def environment(self, config, sandbox):
        return {}

    def arguments(self, request, config, now_ms):
        return ["compact", request.table, "--catalog", config.uri]

    def classify(self, op, result):
        worked = result.returncode == 0 and "swept" in result.stdout
        kind = OutcomeKind.COMMITTED if worked else OutcomeKind.FAILED
        return Outcome(op, kind, reason=result.tails(), planned_actions=int(worked))


class BroomEngine(CliEngine):
    tool = BroomCli()
END
```

What the parts do:

- `honoured_options` lists what broom can do. It can compact and nothing else.
- `locate` finds the program.
- `arguments` turns a wish of the harness into a command.
- `classify` turns the answer of broom into a word that the harness knows. When in doubt it says
  `FAILED`, never `COMMITTED`.

Then put broom on the list of engines, in `src/tidewater/harness/engine_world.py`.

```diff
diff --git a/src/tidewater/harness/engine_world.py b/src/tidewater/harness/engine_world.py
--- a/src/tidewater/harness/engine_world.py
+++ b/src/tidewater/harness/engine_world.py
@@ -38,1 +38,2 @@
+from tidewater.adapters.broom import BroomEngine
 from tidewater.adapters.iceberg_go import IcebergGoEngine
@@ -164,2 +165,3 @@
     "iceberg-go": lambda setup: IcebergGoEngine.discover(setup.config, setup.sandbox, setup.clock),
+    "broom": lambda setup: BroomEngine.discover(setup.config, setup.sandbox, setup.clock),
 }
```

The proof. There is no real broom, so a test makes a tiny one and talks to it through the adapter. It
asks three things: a sweep that works, a sweep that breaks, and a job that broom cannot do.

```sh
cat > tests/adapters/test_broom.py <<'END'
from tidewater.adapters.broom import BroomEngine
from tidewater.adapters.config import CatalogConfig
from tidewater.core.deterministic import ManualClock
from tidewater.core.outcome import OutcomeKind
from tidewater.core.protocols import MaintenanceRequest, drive
from tidewater.core.types import OpKind


def ask_broom(tmp_path, monkeypatch, answer, job):
    tool = tmp_path / "broom"
    tool.write_text(f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo "broom 1.0"; else {answer}; fi\n')
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    config = CatalogConfig(kind="rest", uri="http://127.0.0.1:1/catalog", warehouse="w")
    engine = BroomEngine.discover(config, tmp_path / "sandbox", ManualClock())
    return drive(engine.start(MaintenanceRequest("demo.visits", job)))


def test_a_sweep_that_worked_is_committed(tmp_path, monkeypatch):
    outcome = ask_broom(tmp_path, monkeypatch, 'echo "swept $2"', OpKind.COMPACT)
    assert outcome.kind is OutcomeKind.COMMITTED
    assert "swept demo.visits" in outcome.reason


def test_a_sweep_that_broke_is_failed(tmp_path, monkeypatch):
    outcome = ask_broom(tmp_path, monkeypatch, "exit 1", OpKind.COMPACT)
    assert outcome.kind is OutcomeKind.FAILED


def test_a_job_it_cannot_do_is_unsupported(tmp_path, monkeypatch):
    outcome = ask_broom(tmp_path, monkeypatch, "exit 1", OpKind.EXPIRE)
    assert outcome.kind is OutcomeKind.UNSUPPORTED
END
uv run pytest tests/adapters/test_broom.py --no-cov -q
uv run tidewater check --engine nobody || echo "exit code $?"
```

```text
...[100%]
tidewater: UsageError: --engine takes all or a comma-separated list of tidewater, ..., broom; got 'nobody'
exit code 2
```

The last command asks for an engine that does not exist, so it fails on purpose. Its message lists the
engines that do exist, and broom is one of them.

This proves the adapter. It does not prove that an engine is safe. For that, the scenarios must run
against the real program.

Not run by the test: it needs a real `broom` and local servers, which [this list](ENVIRONMENT.md) names.
It was not tried with broom at all.

```sh
uv run tidewater check --engine broom --tier engine
```

The undo:

```sh
rm src/tidewater/adapters/broom.py tests/adapters/test_broom.py
git restore src/tidewater/harness/engine_world.py
git diff --exit-code
git status
```

```text
...
nothing to commit, working tree clean
```

### Go back

Go back to the original. Keep the copy: problem 9 in part 5 uses it.

```sh
cd ../tidewater
```

## 5. When something goes wrong

Read the last line of the message first. It mostly says what is wrong. The boxes below make each problem
happen on purpose. They start in the folder `tidewater`. `|| echo "exit code $?"` prints the exit code of
a command that failed.

### Problem 1: command not found

The terminal does not know the program. The first word here stands for a terminal that knows no place to
look.

```sh
PATH=/nowhere uv --version || echo "exit code $?"
```

```text
...uv: command not found
exit code 127
```

The fix: close the terminal, open a new one and go back with `cd tidewater`. If the problem is still
there, do "Get uv and Node" again.

### Problem 2: no rule to make target

You are in the wrong folder.

```sh
cd ..
make setup || echo "exit code $?"
cd tidewater
```

```text
make: *** No rule to make target 'setup'.  Stop.
exit code 2
```

The fix: go into the project folder with `cd tidewater`. The command `pwd` shows where you are.

### Problem 3: cannot find package

The parts of the website are not installed. This happens in every new copy.

```sh
git clone --quiet . ../tidewater-bare
cd ../tidewater-bare/web
npm run gen || echo "exit code $?"
cd ../../tidewater
rm -rf ../tidewater-bare
```

```text
...
Error [ERR_MODULE_NOT_FOUND]: Cannot find package ...
...
exit code 1
```

The fix: run `make setup` in the folder of that copy.

### Problem 4: the catalog is not configured

Tidewater does not know where your tables are. Here we ask for a catalog called `shop`, which nobody has
set up.

```sh
uv run tidewater inspect demo.visits --catalog shop || echo "exit code $?"
```

```text
tidewater: EnvironmentProblemError: catalog 'shop' is not configured; set it in ~/.pyiceberg.yaml or PYICEBERG_CATALOG__* variables
exit code 6
```

The fix: leave out `--catalog shop`. Then go to the project folder and run the three `export` lines of
part 3 again. They set up the catalog `default`, which is used when you name none. A new terminal has
forgotten them.

### Problem 5: the name of the table is too short

```sh
uv run tidewater inspect visits || echo "exit code $?"
```

```text
tidewater: UsageError: table must be given as namespace.table, got 'visits'
exit code 2
```

The fix: write the group in front of the name, with a dot between: `demo.visits`. The group is called a
**namespace**. It is like the surname of the table.

### Problem 6: the table is already there

The program that makes the table can only run once.

```sh
uv run python out/make_table.py || echo "exit code $?"
```

```text
Traceback (most recent call last):
...
pyiceberg.exceptions.NamespaceAlreadyExistsError: Namespace ... already exists
exit code 1
```

The fix: nothing is broken, and you can use the table. To start again, delete it with
`rm -r out/my-table` and do that step from the top.

### Problem 7: unknown scenario

The name has a spelling mistake.

```sh
uv run tidewater check --scenario fragment-and-heel || echo "exit code $?"
```

```text
tidewater: UsageError: unknown scenario 'fragment-and-heel'; known: fragment-and-heal, ...
exit code 2
```

The fix: copy one of the names after `known`.

### Problem 8: the model tier runs the reference engine only

You asked for another engine without its servers.

```sh
uv run tidewater check --engine pyiceberg || echo "exit code $?"
```

```text
tidewater: UsageError: the model tier runs the reference engine only; use --tier engine for other engines
exit code 2
```

The fix: leave out `--engine`. Other engines need `--tier engine` and the programs in
[this list](ENVIRONMENT.md).

### Problem 9: a test fails after a change of colour

The new colour is too pale to read. Here we make the links light blue on a light page, in the copy. If
you have no folder `tidewater-lab`, do "Make a copy to play in" first. Never make this edit in the
original.

```sh
cd ../tidewater-lab
```

```diff
diff --git a/web/src/design/tokens.ts b/web/src/design/tokens.ts
--- a/web/src/design/tokens.ts
+++ b/web/src/design/tokens.ts
@@ -32,3 +32,3 @@
     textMuted: "#2c5478",
-    accent: "#0b5798",
+    accent: "#8fd0f6",
     focus: "#052a52",
```

```sh
cd web
npx vitest run src/design/contrast.test.ts || echo "exit code $?"
cd ..
git restore web
git diff --exit-code
git status
cd ../tidewater
```

```text
...
AssertionError: expected '1.51 fails at least 4.50' to contain 'passes'
...
exit code 1
...
nothing to commit, working tree clean
```

The first number is how much the text stands out. The second is how much it must. The fix: take a darker
colour in the light theme, or a lighter one in the dark theme.

### Problem 10: the port is already in use

A **port** is a numbered door of your computer. The website uses door 4173. There are two messages:

- `Found another Vite preview process for this project`: you started this website before and forgot it.
  The fix: find the other terminal and press Ctrl and C there. Another door does not help.
- `Error: Port 4173 is already in use`: another program stands in the door. The fix: stop that program,
  or use another door as below.

Not run by the test: this command goes on until you stop it. The message and the fix were tried by hand.

```sh
cd web
npm run preview -- --port 4180
```

Stop it with Ctrl and C. Then type `cd ..`.

### Clean up

When you are done with this guide, you can delete the folder `tidewater-lab`, and nothing else is lost.

### Still stuck

Copy the whole message, not only the last line. Say which command you ran and what
`uv run tidewater doctor` prints. Then ask someone, or open an issue where you got the project.

## 6. The words

| Word | What it means |
|---|---|
| adapter | translates between the harness and one engine |
| Apache Iceberg | rules for keeping a table in files, so that many programs can share it |
| catalog | the list of all tables, with the place of each one |
| commit | a saved state of a project in git |
| compaction | copying the rows of many small files into a few large ones |
| curl | a program that downloads files |
| data file | a file that holds rows of a table |
| delete file | a note that says which rows of a data file to skip |
| diff | a list of changed lines: `-` goes away, `+` comes in |
| engine | a program that does maintenance |
| exit code | the number a program leaves when it ends; 0 means all went well |
| expiry | removing old snapshots, and the files only they used |
| git | a program that remembers every change to a project |
| grace window | how long a cleaner waits before it removes a file that no snapshot lists |
| harness | the part of Tidewater that tests engines |
| invariant | something that must be true after every step |
| Linux | an operating system, like Windows or macOS |
| maintenance | housekeeping for a table: compaction, expiry, cleaning |
| make | a program that runs long commands under short names |
| manifest | a part of the list of files of a table |
| metadata | data about the data, such as which files belong to a table |
| MiB | about a million bytes; a byte is the room for one letter |
| mutant | a copy of the engine with a mistake planted on purpose |
| namespace | a group of tables; the part of a table name before the dot |
| Node | the program that runs the tools of the website |
| nvm | a program that installs Node |
| orphan file | a stored file that no snapshot lists |
| partition | a group of files of a table, for example one for each day |
| patch | a file that holds a diff |
| plan | what an engine would do, written down before anything is changed |
| port | a numbered door of a computer; a website listens at one |
| Python | the language the harness and the reference engine are written in |
| reference engine | the small engine that belongs to this project |
| row | one line of a table |
| scenario | a fixed story of writes, deletes and maintenance that every engine must survive |
| search | a run with random steps that looks for a broken invariant |
| snapshot | the list of files of a table at one moment |
| table | rows and columns, like a class register |
| uv | a program that installs Python and the parts a project needs |
| WSL | the part of Windows that runs Linux |

To go on: [how the harness works](HARNESS.md), [how the parts fit together](ARCHITECTURE.md), and
[the rules for changes](../CONTRIBUTING.md).
