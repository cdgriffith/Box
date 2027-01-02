Changelog

Version 9.0.0
-------------

Upgrading from 8

These are the changes most likely to affect you. The comments show the result in 8.3 and in 9.0. All other changes are
listed below.

* **Copies have their own lists.** ``copy()``, ``Box(other)``, ``Box(rows=rows)``, slices of a Box, ``|``, ``+``, ``-``,
  ``update()`` and ``merge_update()`` used to share them. If your code changes a list through a copy on purpose, use the
  original. If it goes on filling a BoxList that is in a Box, put it there with ``box.rows = rows``, which still shares
  it. Copying a Box with long lists takes longer now. A Box that you assign, or append to a BoxList, still shares its
  lists with yours if both have the same options, so building a tree that way works as before.

  .. code:: python

      box = Box(rows=[1])
      box.copy().rows.append(2)
      box.rows  # 8: [1, 2]  # 9: [1]

      rows = BoxList()
      report = Box(rows=rows)
      rows.append(1)
      report.rows  # 8: [1]  # 9: []

* **Copies, slices and operators don't call the __init__ of your subclass.** They take over its attributes instead, as
  ``copy.copy()`` does for any object. Look for these in your classes, as they give no error:

  - An ``__init__`` that gives ``self`` to another object, such as ``Api(self)``. In a copy that object is still the one
    of the original, and changes the original. Make it with a ``functools.cached_property``, then every copy has its
    own.
  - A ``__setitem__`` that saves every change, or tells listeners. A copy has the path or client of the original now, so
    changing it saves to the same place, and so does ``settings | {...}``. Save in a method that you call, such as
    ``settings.save()``.
  - A total of the items as an attribute. A slice has that of the whole Box. Make it a ``property``.

  .. code:: python

      class Config(Box):
          def __init__(self, *args, path=None, **kwargs):
              super().__init__(*args, **kwargs)
              object.__setattr__(self, "path", path)
              object.__setattr__(self, "api", Api(self))  # as a cached_property it is right in 8 and 9

      config = Config(path="app.yml")
      config.copy().path  # 8: None  # 9: 'app.yml'
      config.copy().api is config.api  # 8: False  # 9: True

* **copy.deepcopy() raises TypeError if your subclass has an attribute that can't be copied**, such as a lock or an open
  file: "cannot pickle '_thread.lock' object". Before, ``__init__`` made a new one. Use ``box.copy()``, the copy has its
  own Boxes and lists now. It shares all other values and the lock.

* **A BoxList with items is copied into a Box that has other options**, such as a ``DDBox``, a ``ConfigBox`` or a
  subclass of your own, and its items get these options and this class. Append to ``box.rows`` from then on, not to your
  own list. If the ``__init__`` of your subclass takes something else first, such as a path, it gets the items there:
  they end up empty without an error, or it raises ``RecursionError`` or ``TypeError``. Pass ``box_class=Box`` to
  ``super().__init__()`` then. Nested dicts needed that already.

  .. code:: python

      rows = BoxList([{"userName": "a", "zip": None}])
      box = Box(camel_killer_box=True, default_box=True)
      box.rows = rows
      rows.append({"userName": "b"})
      len(box.rows)  # 8: 2  # 9: 1
      box.to_dict()["rows"][0]  # 8: {'userName': 'a', 'zip': None}  # 9: {'user_name': 'a'}

* **The items of a BoxList lose a class of their own in a Box**, also in a plain ``Box``. Methods of that class are
  missing then: "'Box' object has no attribute". Pass ``box_intact_types=(Track,)`` to the Box to keep them. Copies of
  the Box share them, as before.

  .. code:: python

      class Track(Box):
          pass

      tracks = BoxList([{"name": "a"}], box_class=Track)
      type(Box(tracks=tracks).tracks[0]).__name__  # 8: 'Track'  # 9: 'Box'
      type(Box(tracks=tracks, box_intact_types=(Track,)).tracks[0]).__name__  # 8: 'Track'  # 9: 'Track'

* **camel_killer_box adds no underscore after "-", "." and the like.** And the attribute of a key such as "[DEFAULT]" is
  ``DEFAULT``, no longer ``DEFAULT_``, also without camel_killer_box. Access with the original key works as before. Code
  that uses the old names, such as ``box["content-_type"]`` or ``box.content__type``, has to change.

  .. code:: python

      box = Box({"Content-Type": 1}, camel_killer_box=True)
      list(box)  # 8: ['content-_type']  # 9: ['content-type']
      hasattr(box, "content_type")  # 8: False  # 9: True
      hasattr(Box({"[DEFAULT]": 1}), "DEFAULT_")  # 8: True  # 9: False

* **DDBox, or box_dots with default_box: writing through a missing path creates it**, and a path that goes on past a
  text is a missing key. Code that catches the ``TypeError`` has to catch ``BoxKeyError``.

  .. code:: python

      box = DDBox(name="text")
      box["a.b"].c = 1
      "a" in box  # 8: False  # 9: True
      box["name.first"]  # 8: TypeError  # 9: {}
      Box(name="text", box_dots=True)["name.first"]  # 8: TypeError  # 9: BoxKeyError

* **A dict or list from a default_box_attr function becomes a Box or BoxList.** ``box_intact_types=(dict,)`` keeps it.

  .. code:: python

      box = Box(default_box=True, default_box_attr=lambda: {"hits": 0})
      type(box.user).__name__  # 8: 'dict'  # 9: 'Box'

* **box_recast converts every value once and always raises BoxValueError.** Write
  ``except BoxValueError``, from ``box.exceptions``, or ``except ValueError`` in place of ``except TypeError``.

  .. code:: python

      box = Box(price=1, box_recast={"price": lambda value: value * 2})
      (box | {}).price  # 8: 4  # 9: 2
      Box(port=None, box_recast={"port": int})  # 8: TypeError  # 9: BoxValueError

* **The box -= other operator changes the Box itself**, as ``+=`` and ``|=`` do, so other names for it see the change.
  Write ``box = box - other`` for a new one.

  .. code:: python

      box = same = Box(a=1, b=2)
      box -= {"a": 1}
      same  # 8: {'a': 1, 'b': 2}  # 9: {'b': 2}

* **Sets in a frozen Box become frozensets, bytearrays become bytes**, as lists become tuples. They stay that in
  ``to_dict()`` and in copies that aren't frozen. ``merge_update({})`` raises ``BoxError``, as ``update({})`` did.

  .. code:: python

      frozen = Box(tags={"a"}, frozen_box=True)
      isinstance(frozen.tags, set)  # 8: True  # 9: False

* **ConfigBox returns an explicit None default**, finds the keys of ``box_recast`` in any case, and ``list()`` gives
  an empty list for an empty text.

  .. code:: python

      ConfigBox().int("port", None)  # 8: BoxKeyError  # 9: None
      ConfigBox({"PORT": "80"}, box_recast={"port": int}).PORT  # 8: '80'  # 9: 80
      ConfigBox(hosts="").list("hosts")  # 8: ['']  # 9: []

* **bool() of a ConfigBox raises BoxValueError for text that is neither true nor false**, as configparser does. A typo
  used to count as True. ``y``, ``yes``, ``t``, ``true``, ``on`` and ``1`` are True, ``n``, ``no``, ``f``, ``false``,
  ``off``, ``0`` and blank text are False, in any case.

  .. code:: python

      ConfigBox(debug="flase").bool("debug")  # 8: True  # 9: BoxValueError

* **Misspelled options of BoxList, from_yaml and from_toml, and wrong values of box_class and box_duplicates, raise an
  error.** They were ignored or ended up in the data. Remove arguments that ``from_yaml`` and ``from_toml`` never used.
  A ``Box`` can't tell a misspelled option from a key, ``Box(frozen_bx=True)`` still stores it.

  .. code:: python

      Box.from_yaml("a: 1", frozen_bx=True)  # 8: {'a': 1}  # 9: TypeError
      BoxList([{"a": 1}], box_dot=True)  # 8: [{'a': 1, 'box_dot': True}]  # 9: BoxTypeError
      len(Box(a={}, box_class=dict).a) > 0  # 8: True  # 9: BoxTypeError
      Box(box_duplicates="Warn")  # 8: {}  # 9: BoxValueError

* **YAML files are written a little differently.** A datetime has a "T", and the anchor of a string is not kept, as
  those of dicts and lists before. PyYAML writes accents as they are. Long text with a tab or two spaces in a row
  mostly stays on one line, as a line break could change it. Expect a diff when you save a file again.

  .. code:: python

      Box(t=datetime(2024, 1, 2)).to_yaml()  # 8: 't: 2024-01-02 00:00:00\n'  # 9: 't: 2024-01-02T00:00:00\n'
      Box.from_yaml("a: &x text\nb: *x\n").to_yaml()  # 8: 'a: &x text\nb: *x\n'  # 9: 'a: text\nb: text\n'

* **python-box[all] and python-box[toml] install tomli-w, no longer toml.** Lists are written over several lines and
  ``None`` raises ``TypeError``, which the toml package left out. Code that imports ``toml`` itself has to install it.

  .. code:: python

      Box(a=1, b=None).to_toml()  # 8, toml: 'a = 1\n'  # 9: TypeError

All changes

* Adding csv writer options such as delimiter, quoting, fieldnames and extrasaction to BoxList.to_csv(), matching the reader options of BoxList.from_csv(). fieldnames sets the columns and their order (thanks to joy670)
* Adding Box options, CSV and type names such as "YAML" and "yml" to box_from_string, as box_from_file has them, and adding the function to ``from box import *``
* Adding parse_float to from_toml(), as tomllib has it, and cls to from_json(), as json has it
* Adding support for any Mapping, such as MappingProxyType or ChainMap, to ``|``, +, -, ``|=`` and += of a Box
* Adding keywords to merge_update(), as update() takes them: merge_update(mapping, key=value)
* Adding [0, 1] indexes to the lists of a frozen Box, as a BoxList has them
* Adding the "toon" extra, python-box[toon] installs toon-format. It is not part of python-box[all]
* Adding box.exceptions.BoxNotDictError, raised when from_json and the others of Box find a list, which BoxList can load. It is a BoxError, as before
* Changing Box to be faster: copy.deepcopy(), merge_update() and + by up to three times, copy(), ``|``, - and slices by up to two times, and building a Box from keys such as "remote-id", "class" and 42 (thanks to lkjsxc). A large ConfigBox, removing all items with popitem(), and a long BoxList with comments no longer take four times as long for twice the data (thanks to leofratu), and deleting a key of a camel_killer_box by its original spelling no longer searches all keys (thanks to linhongyu510)
* Changing error messages to say more: box_from_file and box_from_string include the message of the parser, number keys in from_msgpack name strict_map_key=False, those of box_recast name the key and no longer quote what is in a dict, list or long text, and a box_dots path without a parent, such as Box({"10.0.0.1": "db"}, box_dots=True), says what is missing and which options help
* Fixing to_json, to_yaml, to_toml, to_msgpack, to_toon and to_csv emptying or cutting off an existing file when the data can't be converted, for example Box(a=object()).to_json(filename=...) (thanks to tm-droid and Turkish)
* Fixing "self", "cls" and "_force_unfrozen" not working as keyword keys, unlike dict: Box(self=1), update(self=1) and merge_update(self=1) raised TypeError, and merge_update(_force_unfrozen=True) changed a frozen Box
* Fixing attributes of keys that are not valid names, such as "user-id": they were missing for keys that default_box creates (thanks to deadmigisnow) or a subclass sets before Box.__init__, after deleting another key with the same attribute, and for keys such as "user[_id]" with camel_killer_box_keep_keys. Assigning to the one of a number key, box.x8080 = "web", raised TypeError
* Fixing a rejected assignment changing the Box, for example by box_recast: it could take over the attribute of another key, leave empty parents behind or replace a list item
* Fixing a frozen Box with box_dots and default_box raising BoxError when a dotted key comes before a dict for the same key (thanks to deadmigisnow)
* Fixing merge_update(), + and += raising AttributeError when merging a dict into a dict subclass kept by box_intact_types. The value is now replaced (thanks to mzmzgithub)
* Fixing pandas.NA as a key raising TypeError: Box(series.value_counts(dropna=False).to_dict())
* Fixing some values of default_box_attr raising an error on lookups, such as NumPy arrays and dicts with keys that are not strings, and pop() of a missing key adding keys
* Fixing ConfigBox int(), float(), bool() and list() raising IndexError or TypeError instead of returning the default when a box_dots path ends at a missing list item or goes on past a value
* Fixing Box[str, int](...) storing an "__orig_class__" key, fromkeys() raising BoxError for a class that is frozen by its _box_defaults, and BoxList(box_intact_types=[...]) raising TypeError
* Fixing from_yaml with box_dots, and Box(other, box_dots=True), losing the comments of keys that become a path: "log.level: debug  # for now" keeps its comment at "level"
* Fixing comments getting lost: of the items of a BoxList that is assigned to a slice, as in rows[1:] = other, and in copies with camel_killer_box or modify_tuples_box. Slicing a BoxList with an index object that changes when it is read no longer puts comments on the wrong items (thanks to leofratu)
* Fixing BoxList.to_toml() raising AttributeError instead of BoxError when neither tomli-w nor toml is installed (thanks to cosmoh8sgrass)
* Fixing box_from_file and box_from_string hiding the real error, for example that of box_duplicates="error", and values that YAML can't convert, such as "!!bool x" and the date 2024-02-30, raising KeyError or ValueError. box_from_file and box_from_string now raise BoxError for them, and from_yaml ValueError
* Fixing JSON, TOML and CSV files that start with a byte order mark (BOM), as some Windows programs write them, and strings that still carry the mark, as read from such a file with plain utf-8
* Fixing to_yaml writing YAML that loads as other data or not at all, for some long or unusual strings and keys, ``>`` blocks with indented lines, comments next to lists, sets and blocks of text, and the same date, set or tuple twice in a Box with comments
* Fixing to_yaml(ruamel_typ="safe") failing for a Box loaded from YAML with blocks of text or a !!set, and a comment behind the ``|`` or ``>`` of a block, such as "script: |  # run on start", raising AttributeError in from_yaml
* Fixing two crashes of the compiled wheels, they now raise RecursionError: to_yaml() of a Box with comments and a very deeply nested value kept by box_intact_types, and a box_dots path that starts with "[" in a Box that contains itself under the key ""
* Fixing to_yaml ignoring a Representer, default_flow_style and default_style in ruamel_attrs. They work again as in Box 7
* Fixing BoxList.to_list() not converting a Box in a tuple, which to_yaml() of a BoxList could not write, and copy.deepcopy() of a BoxList in another object copying the objects they share twice (thanks to basil-k-aji-dev)
* Fixing merge_update() and + in the compiled wheels keeping the Box in memory until the garbage collector of Python runs, which could take gigabytes with large values
* Fixing a Box pickled by Box 7 raising KeyError: 'camel_killer_box_keep_keys' as soon as it is changed
* Fixing the type stubs rejecting correct code, for example the result of from_json and the operators in a subclass

Behavior changes

These can change the results of working code. The most important ones are above and in the "Box 9" section of the Major Version Breaking Changes wiki page, with examples.

Copies and operators:

* Changing copies of a Box to have their own lists, as they had their own Boxes. This applies to copy(), Box(other), slices, ``|``, +, -, update(), merge_update() and a BoxList in the data a Box is built from. A Box that you assign, or add with the methods of a BoxList, still shares its lists with yours if both have the same options. If such a Box contains itself, as in a tree whose nodes also have their parent, Box(other), update(), and ``|`` and + with it on the right now raise RecursionError, as to_dict() did before. copy(), slices and operators with it on the left work, the copy contains itself (thanks to ZhenyangZent)
* Changing box.rows = rows, box["rows"] = rows and setdefault() to only share a BoxList that was made with the options of the Box, or that is empty and was made without any. Other lists are copied, so their items get the options: after box = DDBox() and box.rows = BoxList([{"a": {"b": 1}}]), box["rows[0].a.b"] is now 1, previously it raised BoxKeyError. With box_dots, a key such as "app.yaml" in the items is a path then. setdefault() copied every list before
* Changing ``box -= other`` to change the Box in place, as ``|=`` and += do. A frozen Box raises BoxError
* Changing ``-``, slices, ``dict | box`` and dict + box to return the class of the Box itself, as copy() and ``box | dict`` do, previously they returned box_class. That is only the class of nested Boxes
* Changing box - Box(d) to give the same as box - d: Box({"newKey": 1}, camel_killer_box=True) - Box({"newKey": 1}) is now {}, previously {"new_key": 1}. The same goes for box_dots paths and the case of keys in a ConfigBox
* Changing ``|``, +, ``|=``, +=, update() and merge_update() with another Box to take over its comments for keys that are new or have none. Those at the start of the document, also directly above its first key, and at its end are not taken over
* Changing ``*=`` of a BoxList to give every repetition its own Boxes, as * does, and + and * of a BoxList subclass to return that class. A plain list + BoxList still is a plain list
* Changing copy(), copy.deepcopy(), slices and the operators to make a Box or BoxList of a subclass without calling its ``__init__`` and ``__setitem__``, as copy.copy() does for any object. It has the options and attributes of the original and the items as they are stored, and so have the nested Boxes, which also keep a class of their own. Copies no longer lose the data or raise TypeError if ``__init__`` takes something else first, such as a path, no longer reset keys to its defaults or convert values twice, and are never the same Box for a class with one instance. ``dict | box`` and dict + box have the attributes of the Box too, but share no dict, list or set of them. ``box - other`` still asks the ``__setitem__`` and ``__contains__`` of the class which keys are the same, with a Box that has no attributes. If they need one, such as an index of the keys, the keys are compared as Box does it. pickle still calls ``__setitem__``
* Changing copies to have the attributes that a subclass or you set without ``_box_internal_attrs`` as well, and those of the nested Boxes. A dict, list or set is only shared if it is listed there and belongs to the Box itself, not to a nested one, otherwise it is copied, and so are those in it. copy.deepcopy() copies all attributes and raises TypeError for one that it can't copy, such as a lock. The value of a functools.cached_property, or one of another package such as Django, is not taken over, but that of Werkzeug is. Names in ``__slots__`` are not taken over either
* Fixing copies and pickles that differ from the original: they now keep None values that were set on a default_box, a key that has a dot in its name, the key that an attribute stands for if there are several, the attributes of a BoxList, box_namespace=False and the options of a DDBox made with other ones, such as DDBox({"a.b": 1}, box_dots=False). pickle of a BoxList subclass raises TypeError for an attribute it can't store, such as a lock
* Fixing box_recast running again on values it already converted, in copies, operators, update() and merge_update(). Each value is now converted once, so b | {} equals b
* Fixing ``|`` and + changing their left operand when a box_dots path goes through a list or an object such as a UserDict: ``box | {"servers[0].port": 2}`` changed box too
* Changing box_dots paths that end in a UserDict or another container that Box doesn't convert: a Box is stored there as it is, also by merge_update() and +, and a BoxList as a copy with the options of the Box, also by update() and ``|``. box[path] = value still stores both as they are
* Fixing ``box.nested |= {...}`` and += replacing the nested Box with a copy, other references to it now stay part of the Box as with dict. The same goes for the items of a BoxList
* Fixing merge_update() and + raising BoxKeyError for a box_dots path in a nested dict: Box({"a": {"b": {"x": 1}}}, box_dots=True) + {"a": {"b.c": 1}} now gives {"a": {"b": {"x": 1, "c": 1}}}
* Fixing subtraction looking at the values on the right: box - {"a": None} now removes "a" with default_box too, and a path such as {"a.b": 1} removes only what it leads to. Subtracting anything that is not a mapping, and pop() with too many arguments, raises BoxTypeError, previously BoxError
* Fixing subtracting from a frozen Box leaving the nested Boxes of the result mutable (thanks to Ishaan Harish)
* Fixing subtraction and slices of a Box losing comments and internal attributes. Of a class with its own __getitem__ they hold the stored values, as copy() does
* Fixing BoxList + and * raising BoxTypeError for objects that have these operators themselves, such as a NumPy array. They work again as in Box 7

Missing keys and default_box:

* Changing writes to the default of a missing box_dots path to create the path, as the chained form does: after box["a.b"].c = 1 a DDBox is now {"a": {"b": {"c": 1}}}, previously it stayed empty. Reading such a path still adds nothing
* Changing default_box_create_on_get with box_dots to also store the default for get("a.b") and getattr, as box["a.b"] does
* Changing lookups of a missing box_dots path with a dict as default_box_attr to go through the defaults of the parents: with default_box_attr={"stats": {"hits": 0}}, box["user.stats.hits"] is now 0, previously the whole default
* Changing writes to a missing box_dots path with a dict as default_box_attr to give the parents their defaults, as the chained form does: with default_box_attr={"stats": {"hits": 0, "miss": 0}}, box["user.stats.hits"] = 5 now also stores "miss", previously only {"user": {"stats": {"hits": 5}}}. The data a Box is made from stays as it is. A path that goes on below a default such as None or 0 keeps that value, as it does for a stored one: box["user.stats.hits.max"] = 5 is stored in "stats" under the key "hits.max"
* Changing a dict or list returned by a default_box_attr function to be converted like every other value: with default_box_attr=lambda: {"a": 1}, box.x.a is now 1, previously box.x was a plain dict
* Changing missing keys named "shape" and "getdoc" in IPython and Jupyter to return the default as in a script, previously they were None. With default_box_create_on_get they still are
* Fixing an assignment into a nested dict of a default_box_attr dict being lost: with default_box_attr={"stats": {"hits": 0}}, box.user.stats.hits += 1 now creates "user"
* Fixing default_box ignoring box_class and the other options for missing keys, previously box.a.b could raise BoxKeyError
* Fixing default_box hiding an AttributeError raised in a property of a subclass, and returning a default for an attribute in _box_internal_attrs that isn't set. Both now raise BoxKeyError
* Fixing lookups changing a frozen Box with default_box_create_on_get, and so its hash. The default is no longer stored in it
* Fixing box_namespace missing the parent keys of Boxes in nested lists, and holding keys as they were before camel_killer_box renamed them

Paths with box_dots:

* Changing a box_dots path that goes on past text, bytes or a tuple to be a missing key, as past a number: Box(a="text", box_dots=True)["a.b"] now raises BoxKeyError and a DDBox returns its default, previously both raised TypeError (thanks to Ishaan Harish). A path that goes on in a list without an index, such as "rows.x", still raises TypeError
* Changing a repeated key with box_dots to keep only the last value, as without box_dots: Box([("a", {"x": 1}), ("a", {"y": 2})], box_dots=True) is now {"a": {"y": 2}}, previously the dicts were merged. Dotted keys such as "a.x" still merge with "a"
* Changing box_dots_exclude to also keep keys with a "[", if it matches the whole key: box_dots_exclude=r"v1.*" now keeps "v1.0[beta]", previously it was always a path. "v1" still allows the path "v1[0]"
* Fixing the paths of keys(dotted=True) and items(dotted=True) not being those that box[path] takes. Int keys are now listed: Box({"ports": {80: "http"}}, box_dots=True).keys(dotted=True) gives ["ports.80"], previously ["ports"] (thanks to Daniil Pak and laoyuansu). A value that no path reaches is listed with the key it is in
* Fixing box_dots paths that go through a list not reaching int keys: with {"l": [{5: "x"}]}, box["l[0].5"] = "y" now changes the key 5, previously it added a second key "5" (thanks to Daniil Pak)
* Fixing in, get(), pop() and setdefault() not following box_dots paths into a dict kept by box_intact_types, while box["a.b"] did
* Fixing box_dots losing keys when a path and a dict for the same parent are in the data: Box({"a.b.c": 1, "a": {"b": {"d": 2}}}, box_dots=True, default_box=True) now gives {"a": {"b": {"c": 1, "d": 2}}}, previously {"a": {"b": {"d": 2}}}
* Fixing box_dots writing to the nested value when the Box has the whole key, such as "log.db", which reading returns. The key itself is now written
* Fixing box_dots with default_box replacing a list, tuple, date or set in a list when a path goes on below it: box["rows[0].x"] = 5 now raises TypeError. Only None, numbers and strings still make way
* Fixing box_dots paths through a list in a frozen Box and through tuples converted by modify_tuples_box, they raised BoxError or were stored as a literal key
* Fixing unusual box_dots paths such as "a.--5" raising ValueError, also from in and get(), and "l[0]..a" being the same as "l[0].a". They are now looked up like other keys

Keys and attributes:

* Changing camel_killer_box to add no underscore after a separator: "Content-Type" is now stored as "content-type", previously "content-_type". box["Content-Type"] works as before, but is not found in a Box pickled by an earlier version
* Changing the attribute of keys with other characters on both sides to have no underscore at the end: "[DEFAULT]" is now box.DEFAULT, previously ``box.DEFAULT_``. box_duplicates now also reports it next to "DEFAULT"
* Changing every error raised by a box_recast type or function to BoxValueError, with the original error as its cause: Box(a=None, box_recast={"a": int}) previously raised TypeError
* Changing box_duplicates "error" and "warn" to report keys of one dict that camel_killer_box turns into the same key, such as {"fooBar": 1, "foo_bar": 2}, previously the last one replaced the others silently. Other values than "ignore", "warn" and "error" raise BoxValueError
* Changing BoxList to raise BoxTypeError for unknown options, BoxList([{"a": 1}], box_dot=True) previously added "box_dot" to every dict in the list
* Fixing attribute assignment changing another key than attribute access reads: with Box({"user_id": 1, "user-id": 20}), box.user_id = 5 now sets "user_id", previously it changed "user-id" (thanks to 404rez)
* Fixing SBox and DDBox not protecting the method names that Box protects, such as merge_update: setting one as an attribute now raises BoxKeyError, previously it stored a key that attribute access could not reach (thanks to Karim Masmoudi)
* Fixing box_recast to a Box subclass storing a plain Box, and box_recast not finding CamelCase keys by their stored name: Box({"IdNum": "5"}, camel_killer_box=True, box_recast={"id_num": int}) now gives {"id_num": 5}, previously {"id_num": "5"}
* Fixing camel_killer_box naming members of a (str, Enum) class by the name of the member: Level.LOW = "low" is now stored as "low", previously "level.low"
* Fixing attributes of some keys with non-ASCII letters, such as "µ", not being found in source code, where Python normalizes names
* Fixing box.box being the package instead of its module box.py: box.box.BoxList and box.box.ConfigBox no longer exist, use box.BoxList and box.ConfigBox. box.box.Box and ``from box.box import Box`` work as before

ConfigBox:

* Changing bool() and getboolean() to raise BoxValueError, a ValueError, for text that is neither true nor false, as configparser does. Before, "disabled" and a misspelled "flase" were True. Blank text is now False, as empty text is
* Changing ConfigBox to match the keys of box_recast in any case: ConfigBox({"PORT": "80"}, box_recast={"port": int}) is now {"PORT": 80}, previously "80"
* Changing ConfigBox with box_dots to merge a dict into the parent that a dotted key created in another case: ConfigBox({"srv.x": 1, "SRV": {"y": 2}}, box_dots=True, default_box=True) is now {"SRV": {"x": 1, "y": 2}}, previously srv.x was lost
* Changing the ConfigBox helpers such as int() and getboolean() to return an explicit None default for a missing key: box.int("port", None) previously raised BoxKeyError
* Fixing ConfigBox bool(), int(), float() and list() converting a method when the key is missing: ConfigBox().bool("update") was True and now raises BoxKeyError
* Fixing ConfigBox attributes of keys that are not valid names only being found in the exact case: ConfigBox({"max-retries": 3}).MAX_RETRIES is 3 again as in Box 7, previously it raised BoxKeyError (thanks to juno-kyojin)
* Fixing ConfigBox.list() failing when the value already is a list or tuple, it now returns a copy as a list. An empty string or "[]" now gives [], previously [""], and "cam[0], cam[1]" keeps its last bracket. Other values raise BoxTypeError (thanks to baimo)
* Fixing ConfigBox merge_update() and + renaming and moving keys before the values are merged: merging {"New": 2, "EXISTING": 3} into ConfigBox(Existing=1) now gives the order New, EXISTING, previously EXISTING, New (thanks to Zaid Abu Baker)

Frozen Boxes, tuples and box_intact_types:

* Changing a Box that isn't frozen to unfreeze the Boxes in lists it gets from a frozen one: b = Box(Box(l=[{"x": 1}], frozen_box=True)); b.l[0].x = 2 now works, previously it raised BoxError. b.l stays a tuple
* Changing lists to leave types in box_intact_types alone, as Box does with a direct value. Previously a Box in a list took over default_box, box_dots and the other options of the outer Box
* Changing modify_tuples_box to keep the type of namedtuples and convert their contents: Box(p=Point({"a": 1}, 2), modify_tuples_box=True).p.x is now a Box, previously p was a plain tuple. box_dots paths such as "p[0]" don't go through a namedtuple. Tuples in lists are converted too, and a list in such a tuple is now a BoxList, previously it became a tuple
* Fixing #428 sets and bytearrays in a frozen Box or BoxList staying mutable, which also made it unhashable. They are now stored as frozenset and bytes, also inside tuples, the same as lists become tuples: type(Box(a={1}, frozen_box=True).a) is now frozenset, previously set. Types in box_intact_types stay as they are (thanks to Abdullah Zia)
* Fixing a dotted path in the data of a new Box changing a frozen Box that box_intact_types keeps as it is, it now raises BoxError
* Fixing merge_update() on a frozen Box only raising once it stores something. An empty update now raises BoxError too, as with update()
* Fixing frozen Box + dict storing lists as BoxList where ``|``, dict + Box and the constructor store tuples, so equal data did not compare equal
* Fixing box_intact_types being ignored in the lists of a frozen Box, in tuples with modify_tuples_box, for a dict or list as default_box_attr, and by box_merge_lists="merge" (thanks to basil-k-aji-dev)
* Fixing to_dict() turning namedtuples into plain tuples, they are kept again as in Box 7. to_yaml still writes them as sequences

Subclasses:

* Changing nested Boxes to use the _box_defaults of their box_class unless the option was passed: Box(a={"b": {"c": 1}}, box_class=DDBox).a["b.c"] is 1 again as in Box 7, previously the nested DDBox had box_dots and default_box turned off
* Changing box_class to raise BoxTypeError for a class that is not a subclass of Box. Previously box_class=dict wrote the Box options into the nested dicts. Use box_intact_types=(dict,) to keep dicts as they are
* Changing _box_internal_attrs to add to the names of the parent classes, previously they replaced them. A single name can be a string
* Changing assignment to and deletion of attributes of a subclass to use its descriptors and functools.cached_property, as for properties. Previously the value was stored as a key that attribute access never read. A plain class attribute still hides a key of the same name
* Changing pop() to look whether the key is in the Box first, as get() does. A subclass that finds keys in another spelling in its ``__getitem__`` needs a ``__contains__`` that does too
* Changing StrictBox with camel_killer_box and box_dots to let setattr(box, "CamelCase.field", 4) change an existing field, previously it raised BoxKeyError
* Fixing a class that always returns the same Box losing its comments when it is called again. If several keys have the same attribute, the attribute now also stays with the same key
* Fixing a passed box_class being ignored below the lists of a frozen Box, if that class has another box_class in its _box_defaults
* Fixing _box_defaults of a second base class being ignored, class Both(ConfigBox, DDBox) now has the options of DDBox

Files and formats:

* Changing python-box[all] and python-box[toml] to install tomli-w, previously the old toml package, which is still used when tomli-w is missing
* Changing from_yaml with ruamel.yaml, and from_toml, to raise TypeError for unknown arguments, previously they were ignored. Loader, which only PyYAML uses, is still accepted with ruamel.yaml
* Changing the error for a missing file, or a missing folder when saving, to a box.exceptions.BoxFileNotFoundError in every format. It is both a BoxError and a FileNotFoundError, previously from_json raised FileNotFoundError and the others BoxError. Use str(error) for the message, args[0] is the error number
* Changing from_yaml to raise BoxError once the aliases in a document add more than a million items, as every alias becomes a copy and a text of 300 bytes could take all memory. max_alias_items changes the limit, None turns it off. Mappings that are used as keys count as well. "Data From Outside" in the README has more about data you don't trust
* Changing to_yaml to write every datetime with a "T" between date and time: 2024-01-02T03:04:05+00:00, previously 2024-01-02 03:04:05+00:00. Subclasses of datetime are written the same way, and NaT of pandas as null
* Changing to_yaml with PyYAML to write accents and other scripts as they are, as ruamel.yaml does: "name: é", previously ``name: "\xE9"``. allow_unicode=False still escapes them
* Changing to_toml() to raise TypeError for the values and keys TOML has no type for, whichever package writes it. The toml package left out None (thanks to Turkish) and wrote sets, bytes and paths as something else. A time with a time zone raises ValueError
* Changing BoxList.to_json(multiline=True) to raise BoxError together with indent, previously it wrote text that from_json can't read
* Fixing to_toml() losing or changing data when the toml package is the writer, such as dicts in the lists of a frozen Box and blocks of text from YAML
* Fixing from_toml(), box_from_file() and to_toml() ignoring encoding and errors for TOML files
* Fixing Box.from_toml(""), Box.from_toon("") and from_yaml("") of Box and BoxList raising BoxError, they now return an empty Box or BoxList (thanks to Leon Saier and Saifullah Fayyaz)
* Fixing BoxList.from_toml() accepting a value that is not a list: BoxList.from_toml('toml = "hi"') now raises BoxError, previously it returned BoxList(["h", "i"]) (thanks to cosmoh8sgrass)
* Fixing #423 to_yaml with PyYAML writing tuples, so also the lists of a frozen Box, with a "!!python/tuple" tag that from_yaml could not read. They are now plain sequences as with ruamel.yaml. Tuples used as keys keep the tag (thanks to Harsh Narain)
* Fixing from_yaml(ruamel_typ="safe") ending the process, instead of raising RecursionError, for a document that is nested thousands of levels deep when ruamel.yaml.clib is installed
* Fixing from_yaml with ruamel.yaml giving its own types for timestamps, "!!str 8080" and a plain "=". They are now datetime and str, as with PyYAML
* Fixing to_yaml writing the wrong value when strings from two YAML documents have the same anchor name. The anchors of strings are now dropped, as those of dicts, lists and numbers already were
* Fixing BoxList.from_yaml losing the data of a "<<" merge key when its anchor is in a nested list
* Fixing from_yaml losing comments and blank lines or putting them on the wrong key, for example next to aliases, empty values, blocks of text and nested lists
* Fixing to_yaml changing the text of comments: "#cloud-config", "## Title ##" and the indentation in commented-out lines are now written as they were read. get_comment returns the text with its indentation
* Fixing BoxList.to_csv() writing "Box({...})" for dicts inside the lists of a frozen Box, they are now written as plain dicts
* Fixing the compiled wheels rejecting arguments that the pure Python version takes, such as bytes in from_json

Version 8.3.2
-------------

* Changing keys named "__array__", "__array_interface__", "__array_struct__" and "__cuda_array_interface__" to only be found by item access such as box["__array__"], not as attributes, which NumPy reserves for its own use. Updating is recommended if you pass Boxes with data from an untrusted source to NumPy
* Fixing from_yaml with ruamel_typ="safe", "base" or "unsafe" crashing the Python interpreter (segmentation fault) for data that is nested too deep, if ruamel.yaml.clib is installed, as it is together with ruamel.yaml 0.18 and older. It now raises RecursionError. An anchor name that is used twice now gives a ReusedAnchorWarning there too, as without ruamel.yaml.clib, previously ComposerError

Version 8.3.1
-------------

* Fixing from_yaml crashing the Python interpreter (segmentation fault) in the compiled wheels for a YAML alias that points to a container it is in, such as ``&x [1, *x]`` or ``&x {a: {b: *x}}``. Loading YAML from an untrusted source could be used to stop the process. Aliases to the direct container load as before Box 8, longer loops raise RecursionError
* Fixing other data that contains itself or is nested too deep crashing the compiled wheels the same way: constructors, keys(dotted=True), ``-``, merge_update() with box_merge_lists="merge", hash() and dotted keys with thousands of parts. They now raise RecursionError, as the pure Python version does
* Changing how deep data can be nested in the compiled wheels to a few hundred levels (about 250 on Python 3.11 and 330 on later versions), close to the pure Python version. Deeper data raises RecursionError, it could crash the interpreter in threads with a stack of 2 MB or less
* Fixing writing below thousands of missing keys of a default_box crashing the compiled wheels
* Fixing a list that contains itself in a frozen Box using up all memory on Python 3.15, also without compiled code. It now raises RecursionError
* Fixing hash() of a frozen BoxList that contains itself crashing the same way, it now raises BoxTypeError

Version 8.3.0
-------------

* Fixing ConfigBox with camel_killer_box losing the comment of a key written in another case, for example box["HOST"] = 1 over a commented "host"

Behavior changes

* Fixing camel_killer_box with box_dots not finding the stored key when writing with its original spelling: box["NewKey.x"] = 1 now changes box.new_key.x, previously it raised BoxKeyError, or added a second "NewKey" key with default_box. update(), merge_update(), setdefault() and the constructor had the same problem (thanks to Dipak Chaudhari)
* Fixing default_box storing a missing key under its original spelling with camel_killer_box: box.NewKey.x = 1 now gives {"new_key": {"x": 1}}, previously {"NewKey": {"x": 1}} and box.new_key was still empty. The same goes for default_box_create_on_get (thanks to Dipak Chaudhari)
* Fixing ConfigBox merge_update() and + storing a key in the incoming spelling with camel_killer_box: ConfigBox({"Host": 1}, camel_killer_box=True) + {"HOST": 9} now gives {"host": 9}, previously {"HOST": 9} (thanks to Saiyam Verma)

Version 8.2.0
-------------

* Adding a `maintainer-check` Claude Code skill for triaging new PRs, issues and comments, security reviewing outside PRs before their CI runs, and planning releases
* Adding ty 1.4.0 type checking to CI and pre-commit, next to mypy
* Changing #388 the tests workflow to pin the coverage job's actions to commit SHAs, use a read-only token, not persist checkout credentials, and drop the unused GITHUB_TOKEN from the test step (thanks to rahul05ranjan)
* Changing the type stubs: `box_dots_exclude` accepts a compiled `re.Pattern`, `BoxList(iterable=None)` is allowed, and `toml_decode_error` is typed as the TOMLDecodeError class, all matching the runtime
* Changing release builds to skip the uv cache
* Fixing #392 ConfigBox bool(), int(), float() and list() (and getboolean(), getint(), getfloat()) ignoring an explicit default for a missing key when default_box is on: bool() returned False and the others raised TypeError (thanks to Pratyush Deo Singh)
* Fixing BoxList.from_csv raising csv.Error on a CSV string that uses carriage returns (\r) as record separators, while the same data from a file worked. CSV strings are now read with newline="" like files, so \r, \n and \r\n record endings all work and line breaks inside quoted fields are kept as is (thanks to Mayank Dhingra)
* Fixing a union (|) with a frozen Box or ConfigBox leaving the new nested Boxes and BoxLists mutable, so the result could not be hashed, in either operand order (box | dict and dict | box) (thanks to SHANN)
* Fixing a frozen Box with box_dots and default_box raising BoxError when a dotted key needs a missing parent while the Box is built or combined, e.g. Box({"a.b": 1}, frozen_box=True, box_dots=True, default_box=True), dict + frozen Box and frozen Box + dict
* Fixing a dotted key on a frozen Box with box_dots raising BoxError when its parent already exists while the Box is built or combined, e.g. frozen Box | {"n.x": 2} where n is a nested Box
* Fixing an unfrozen Box given a frozen BoxList, e.g. by Box(frozen_box), unfrozen | frozen, unfrozen + frozen or update(), sharing that list and unfreezing it in place, so the frozen Box could be changed. The unfrozen Box now gets its own copy
* Fixing set_comment accepting characters YAML doesn't allow in a document (C1 control characters such as \x80 or \x9b, lone surrogates, U+FFFE and U+FFFF), so to_yaml wrote YAML that could not be loaded again. They are now rejected with BoxValueError like the other control characters (thanks to Marco)
* Fixing a default_box_create_on_get lookup of a missing box_dots list path such as box["l[0]"] storing the default under an empty-string key ({"l": {"": [{}]}}) instead of creating a list as assignment does ({"l": [{}]}) (thanks to Allyson Santos)
* Fixing BoxList.extend() and += dropping the item comments of the added BoxList, while + kept them (thanks to hemreduru)
* Fixing BoxList slice assignment and deletion evaluating index objects twice when the list has item comments, which could raise after changing the list and leave comments at the wrong positions (thanks to longint2)
* Fixing dotted membership checks and Box.get() raising AttributeError when a path continues past a list item such as None or an integer. Indexing such a path directly now raises TypeError (thanks to mlu007)
* Fixing BoxList.to_csv raising IndexError on an empty BoxList and AttributeError on non-dictionary rows, and BoxList.from_csv raising TypeError on an empty string or no input. All of these now raise BoxError, like the other converters (thanks to Ray Tian)
* Fixing BoxList.to_csv rejecting rows that have the same columns in a different order. The first row sets the column order (thanks to Leo)

Behavior changes

* Fixing #385 get() and setdefault() converting an explicit dict or list default whose type is in box_intact_types. Box(box_intact_types=(dict,)).get("missing", value) now returns value itself, previously a new Box (thanks to Gambit-Checkmate)
* Fixing #397 camel_killer_box membership tests ignoring the original spelling: "NewKey" in Box({"NewKey": 1}, camel_killer_box=True) is now True, previously False. get() now finds the value, pop() removes it and setdefault() no longer overwrites it, also for the first segment of a box_dots path (thanks to bulbshalb23)
* Fixing an empty YAML sequence loading as a Box: box_from_string("[]", string_type="yaml") now returns a BoxList, previously an empty Box. Box.from_yaml("[]"), BoxList.from_yaml("{}") and scalar documents such as false or 0 now raise BoxError, previously they returned an empty container (thanks to Abitamim Bharmal)
* Fixing keys(dotted=True) and items(dotted=True) not listing the paths inside a frozen Box's lists: Box({"a": [{"x": 1}]}, box_dots=True, frozen_box=True).keys(dotted=True) now gives ["a[0].x"], previously ["a"]. Tuples converted by modify_tuples_box are listed the same way (thanks to AdamT77)
* Fixing slicing a BoxList returning a plain list, losing its box_options (box_dots, frozen_box) and its comments, while copy(), + and * already kept them: BoxList([1, 2, 3])[1:] is now a BoxList with the same options, the comments of the items it selects and the document comments, previously a plain list. The items are still the same objects as in the list, and a slice of a frozen BoxList is now frozen (thanks to Turkish)

Version 8.1.0
-------------

* Adding #147 StrictBox to reject new fields in attribute assignments while allowing explicit dictionary updates (thanks to Nash Aschenbath)

Behavior changes

* Box.get(key, default) with a dict or list default now builds it with the Box's own options and box_class, as setdefault() already did, instead of a plain Box or BoxList. For example a default from a Box with box_dots, default_box or camel_killer_box now uses those options, a Box subclass returns its own class, and a default from a frozen Box is now frozen. The default is still not stored in the Box (thanks to Enes Kartal)
* Fixing #366 update() and merge_update() (also for ConfigBox) testing the truth value of their argument before reading it: iterables without a truth value, such as a NumPy array of key / value pairs, are now read instead of raising, and a non-empty mapping whose __bool__ returns False is now read instead of skipped. Only None (or no argument) is skipped now, so a falsy argument that is not iterable, such as 0 or False, now raises TypeError like dict.update does, previously it was ignored (thanks to Yash Dhankhar)

Version 8.0.2
-------------

* Fixing #368 adding to a frozen Box leaving the new nested Boxes and BoxLists mutable, so the result could not be hashed, also for a plain dict + frozen Box (thanks to Vansh Jenikumar Barfiwala)
* Fixing BoxList.copy() returning a plain list instead of a BoxList, losing its box_options (box_dots, frozen_box) and item comments, so a frozen BoxList's copy could be changed (thanks to Waseem Mushtaq)
* Fixing slicing a frozen Box, e.g. box[:2], raising BoxError instead of returning a frozen Box (thanks to anticipate218)
* Fixing box_from_string(string_type="yaml") raising TypeError instead of BoxError when no YAML library is installed and Box is not compiled with Cython (thanks to SU, Yanyu)
* Fixing BoxList.from_csv and box_from_file for a csv file raising TypeError on Box options such as frozen_box and on csv reader options such as delimiter (thanks to youdie006)
* Fixing default_box_attr with a non-empty list returning an empty BoxList, it now returns a copy of the list (thanks to imsurya26)
* Fixing #373 Box(obj), update(obj) and merge_update(obj) misreading an object that has keys() and item access but is not a Mapping, such as a sqlite3.Row: the constructor read it as an iterable of pairs (wrong data, or TypeError), and update() and merge_update() iterated it for its keys where dict.update calls keys(). All three now read it as dict() does (thanks to Greg Stein)
* Fixing #375 calling BoxList.__init__ again appending to the existing items instead of replacing them like list does, and growing without end when passed itself (thanks to GreedyC)
* Fixing #377 ConfigBox deleting the existing value (and its comment) when setting or updating a differently-cased key fails box_recast (thanks to Amal Saidov)

Version 8.0.1
-------------

Breaking changes

These change how Box.update (and the ``|`` and ``|=`` operators, which use it) store values. Code that relied on the old behavior may see different data after upgrading. See the "Box 8.0.1" section of the Major Version Breaking Changes wiki page for before / after examples.

* Fixing #356 update() storing dotted keys literally with box_dots, they are now paths like box["a.b"] = 1 and the Box constructor. Every earlier version (6.x, 7.x, 8.0.0) stored them literally:

  * Box({"a": {"x": 1}}, box_dots=True).update({"a.b": 2}) now gives {"a": {"x": 1, "b": 2}}, previously {"a": {"x": 1}, "a.b": 2}
  * Box(box_dots=True).update({"a.b": 1}) now raises BoxKeyError because "a" does not exist (as box["a.b"] = 1 already did), previously it stored {"a.b": 1}. Add default_box=True to create the missing parents

  (thanks to rahul05ranjan)

* update() now applies the same rules as box[key] = value and the Box constructor, previously it skipped them (thanks to peterolkhov):

  * box_recast converts updated values, and raises BoxValueError when a value cannot be converted, e.g. update(n="12") with box_recast={"n": int} now stores 12, previously "12"
  * camel_killer_box converts updated keys, e.g. update(TimeOut=2) now replaces time_out, previously it added a second TimeOut key
  * box_duplicates checks updated keys, so "error" now raises BoxError and "warn" now warns for keys that collide on attribute access
  * Box subclasses that override __setitem__ now have it called for every updated key

Changes

* Fixing #358 BoxList + and * returning a plain list instead of a BoxList (thanks to rahul05ranjan)
* Fixing #354 BoxList insert, pop, deletion and ``*=`` with an object with __index__ raising TypeError after changing the list when the list has item comments (thanks to parijat1222q and Anish Pentyala)
* Fixing ConfigBox.merge_update consuming one-shot key/value pairs before merging them (thanks to alexbertho)
* Fixing BoxList in-place repetition by zero or a negative count leaving the removed items' comments behind for new items to inherit (thanks to Mrunmayee Daware)
* Fixing a BoxList in a frozen Box only being half frozen: append, extend, insert, pop, remove, clear, sort and reverse still changed it, and it was shared with the Box it came from. A frozen Box now gets its own frozen copy, and a BoxList checks frozen_box on every change
* Fixing copy.deepcopy of a frozen Box leaving the nested Boxes mutable
* Fixing BoxList slice assignment and slice deletion dropping the item comments of every item, comments now stay with the items they were on
* Fixing from_yaml(frozen_box=True) dropping the comments on list items, frozen lists (tuples) now keep comments, and box_dots list paths such as "l[0].x" now work in a frozen Box
* Fixing Box.pop(path, default) raising IndexError for an out of range list index in a box_dots path, it returns the default like get()
* Fixing a failed dotted del creating the parent key with default_box_create_on_get
* Fixing BoxList box_dots indexes such as "[x][1]" being accepted and acting on the wrong item, they now raise BoxTypeError
* BoxList ``+`` and ``*`` (and ``n * BoxList``) keep the item comments, also those of the added BoxList, and ``*=`` repeats them
* Fixing #349 BoxList item comments moving to the wrong items after a box_dots deletion, e.g. del bl["[0]"] (thanks to HocVoNgThai)
* Fixing #349 BoxList.sort() calling the key function twice when the list has comments (thanks to HocVoNgThai)

Version 8.0.0
-------------

Breaking changes

* Box.popitem() now removes the most recently inserted item (LIFO) like dict.popitem(), instead of the first inserted item (thanks to machines-6657)
* Removing support for Python 3.10 as it is EOL, Python 3.11+ is now required
* merge_update now raises BoxValueError for an unrecognized box_merge_lists value instead of silently replacing the list
* Box.copy() / copy.copy() / copy.deepcopy() now return the same class as the original (subclasses of Box, ConfigBox, SBox and DDBox were previously turned into a plain Box / ConfigBox / SBox)
* ConfigBox string keys are now case-insensitive for every kind of access (not only attribute lookups), and a ConfigBox no longer holds keys that differ only by case: the latest write wins, keeping its value and spelling, so ConfigBox({'Foo': 1, 'foo': 2}) is ConfigBox({'foo': 2})
* default_box_create_on_get now defaults to False (#262): looking up a missing key returns the default without storing it, so tools that probe attributes (IPython, Spyder) no longer add keys. Assigning through a missing key still creates it (box.a.b = 1). Changing a default value in place, such as box.tags.append(1) with default_box_attr=[], is no longer kept, pass default_box_create_on_get=True for the old behavior (thanks to wtld for reporting)
* to_yaml writes keys in insertion order with PyYAML and the ruamel safe / unsafe dumpers too (the default ruamel round trip dumper already did), pass sort_keys=True to sort them (#104, thanks to philipsd6 for reporting)
* Box options are no longer named parameters of Box.__new__ / Box.__init__, they are read from keyword arguments (behavior is the same, the type stubs still list them)
* DDBox options can now be overridden, e.g. DDBox(default_box=False)
* to_yaml now writes the comments of YAML loaded with ruamel.yaml's default round trip loader (#184), and get_comment, set_comment and del_comment are new protected key names
* Build and development tooling changed (see below): installing from an sdist now needs setuptools>=77, and building the Cython version from source requires --no-build-isolation

Changes

* Fixing #274 default_box_create_on_get=False not creating missing parent keys on assignment, e.g. box.a.b = 1 (thanks to gyanu2507 for the fix and wrdls for reporting)
* Adding #263 "merge" option for box_merge_lists to merge lists of dictionaries element by element (thanks to ChrisJr404)
* Adding #314 case-insensitive ConfigBox keys for [] access, in, del, update, merge_update and box_dots paths, matching configparser (thanks to binggao1230)
* Adding #184 comments on keys and list items: from_yaml keeps the comments of the document and to_yaml writes them back, and get_comment / set_comment / del_comment manage them on any Box or BoxList (thanks to philipsd6 for the request and michaelaye for the push)
* Adding #296 _box_defaults class attribute so subclasses can change Box option defaults without overriding __init__ (also #223, #210, thanks to marcelloromani, 12rambau and miversen33 for reporting)
* Adding #279 camel_killer_box_keep_keys to keep the original CamelCase keys and only add snake_case attribute aliases (thanks to jacobtomlinson for the suggestion)
* Adding #123 box_dots path segments made of digits also match integer keys, e.g. box['servers.2'] for {'servers': {2: ...}} (thanks to richieadler for reporting)
* Fixing ``in`` and get() returning False / None for box_dots paths through lists, e.g. 'a[0].x' in box, and ``in`` treating substrings of string values as keys ('a.b' in Box(a='xbz'))
* Fixing IndexError setting a box_dots key ending with a dot on a default_box
* Fixing AttributeError instead of BoxKeyError when setting to_msgpack, from_msgpack, to_toon or from_toon as attributes (now protected), and setting other non property class attributes
* Fixing frozen BoxList copy.deepcopy and pickle leaving the contained Boxes unfrozen
* Fixing unpickled BoxList re-creating its Boxes with default options (box_dots, box_class, default_box and so on were lost). BoxList pickles made by earlier versions still load
* Removing the tomli and toml read fallbacks, TOML is always read with tomllib (part of Python 3.11+). Writing still uses tomli-w, or the toml package if installed
* Fixing dict | Box and dict + Box returning a Box without the right side's options (box_dots, default_box, box_class and so on)
* Fixing default_box_attr with classes such as list, int or set raising an error, they now work like defaultdict factories (list gives a BoxList). Only required parameters of a default_box_attr function have to be named key or box_instance
* Fixing ConfigBox.bool treating "off" as True, it now matches the configparser false values
* Reaching 100% line and branch test coverage, enforced in CI
* Updating development dependencies to their latest versions (pytest 9, pytest-cov 7, mypy 2, twine 7, Cython 3.3.1, pre-commit-hooks 6)
* Fixing Box(default_box=True) pop() of a missing key and argparse namespaces (hasattr then delattr) with default_box_create_on_get=False
* Adding #269 internal-only attributes for Box subclasses via _box_internal_attrs (thanks to bwanshoom and gtkacz for the suggestion)
* Adding support for Python 3.15
* Adding manylinux Cython wheels for Python 3.14 and 3.15
* Fixing python_requires to match supported versions
* Updating GitHub Actions to latest major versions
* Fixing #260 nested boxes losing box_dots after pickle (thanks to DSeaStar)
* Fixing #265 unclear error for malformed BoxList bracket indices with box_dots (thanks to Arindam Sikder)
* Fixing #272 frozen_box with lists could not be serialized to YAML / JSON (thanks to apoorvdarshan)
* Fixing #300 CamelCase keys in dotted lookups with camel_killer_box (thanks to Guo Jiarui)
* Fixing #305 dotted keys lost with box_dots when a non-dotted key with the same prefix follows (thanks to J vanBemmel)
* Fixing #308 subclass of Box not preserved for nested boxes after unpickling (thanks to koriyoshi2041)
* Fixing #344 frozen BoxList instances could not be pickled (thanks to Abhinav Maurya)
* Fixing frozen BoxList could be mutated via clear, ``+=`` and ``*=`` (thanks to Vitaliy Voloshin)
* Fixing BoxList.__deepcopy__ not preserving box options (thanks to chuenchen309)
* Fixing second dotted write into an existing BoxList element discarding data (thanks to binggao1230)
* Fixing dicts and lists assigned to BoxList items and slices not being converted (thanks to x0Lazarus)
* Fixing dicts and lists added with BoxList ``+=`` not being converted (thanks to lin)
* Fixing BoxList.extend(self) revisiting its own appended values (thanks to x0Lazarus)
* Fixing BoxList construction testing the truth value of the iterable (thanks to fhgffy)
* Fixing BoxList to_json / from_json multiline not working with strings (thanks to shguild)
* Fixing explicit ensure_ascii option being ignored in JSON output (thanks to fhgffy)
* Fixing Box.pop with an explicit default creating missing values with default_box (thanks to Huanyi Xie)
* Fixing Box.update not accepting a positional source and keyword overrides together like dict.update (thanks to AryanRG)
* Fixing duplicate conversion check raising when re-assigning the same key (thanks to Muneeb Sheikh)
* Fixing deleted keys not releasing their converted attribute alias (thanks to Gary)
* Fixing Box.copy() (and copy.copy / copy.deepcopy) returning a plain Box, ConfigBox or SBox instead of the same subclass
* Moving package metadata from setup.py to pyproject.toml (PEP 621), setup.py now only handles the optional Cython build
* Moving development and CI to uv (dependency groups and uv.lock replace the requirements files) and ruff (replaces black)
* Fixing optional dependency installation examples in README (thanks to Likio3000)
* Fixing #264 ruamel.yaml ScalarFloat / ScalarInt / ScalarBoolean values left as non-builtin types after from_yaml, which broke libraries expecting float / int / bool (thanks to tan_unique)

Version 7.4.1
-------------

* Fixing #303 Wrong version number (7.3.3) in 7.4.0 release (thanks to Michał Górny)

Version 7.4.0
-------------

* Adding #297 'box_dots_exclude' parameter to keep certain keys with dots from being broken down (thanks to J vanBemmel)
* Adding #301 support for TOON serialization format (thanks to richieadler)
* Adding support for YAML width
* Adding support for Python 3.14
* Fixing #291 adding frozen boxes (thanks to m-janicki)
* Removing support for Python 3.9 as it is EOL

Version 7.3.3
-------------

* Mistakenly released 7.4.0 as 7.3.3 in PyPI, same as above

Version 7.3.2
-------------

* Fixing #288 default get value error when using box_dots (thanks to Sébastien Weber)

Version 7.3.1
-------------

* Fixing #275 default_box_create_on_get is ignored with from_yaml (thanks to Ward Loos)
* Fixing #285 Infinite Recursion when accessing non existent list index in a DefaultBox with box_dots (thanks to Jesper Schlegel)


Version 7.3.0
-------------

* Adding tests and Cython releases for Python 3.13
* Fixing #281 consistent error message about missing YAML parser (thanks to J vanBemmel)
* Removing support for Python 3.8 as it is EOL

Version 7.2.0
-------------

* Adding #266 support for accessing nested items in BoxList using numpy-style tuple indexing (thanks to Bit0r)
* Adding tests and Cython releases for Python 3.12
* Fixing #251 support for circular references in lists (thanks to Muspi Merol)
* Fixing #261 altering all `__repr__` methods so that subclassing will output the correct class name (thanks to Gabriel Tkacz)
* Fixing #267 Fix type 'int' not iterable (thanks to YISH)

Version 7.1.1
-------------

* Fixing Cython optimized build deployments for linux

Version 7.1.0
-------------

* Adding #255 defer ipython import for large import speed improvements (thanks to Eric Prestat)
* Adding testing for Python 3.12
* Fixing #253 merge_update box list merge types not populated to sub dictionaries (thanks to lei wang)
* Fixing #257 Two test failures due to arguments having incorrect types (thanks to Michał Górny)
* Fixing stub files to match latest code signatures
* Removing #251 support for circular references in lists (thanks to d00m514y3r)
* Removing support for Python 3.7 as it is EOL

Version 7.0.1
-------------

* Switching off of poetry due to multiple build issues

Version 7.0.0
-------------

* Adding #169 default functions with the box_instance and key parameter (thanks to Коптев Роман Викторович)
* Adding #170 Be able to initialize with a flattened dict - by using DDBox (thanks to Ash A.)
* Adding #192 box_dots treats all keys with periods in them as separate keys (thanks to Rexbard)
* Adding #211 support for properties and setters in subclasses (thanks to Serge Lu and David Aronchick)
* Adding #226 namespace to track changes to the box (thanks to Jacob Hayes)
* Adding #236 iPython detection to prevent adding attribute lookup words (thanks to Nishikant Parmar)
* Adding #238 allow ``|`` and ``+`` for frozen boxes (thanks to Peter B)
* Adding new DDBox class (Default Dots Box) that is a subclass of SBox
* Adding #242 more Cython builds using cibuildwheel (thanks to Jacob Hayes)
* Fixing #235 how ``|`` and ``+`` updates were performed for right operations (thanks to aviveh21)
* Fixing #234 typos (thanks to Martin Schorfmann)
* Fixing no implicit optionals with type hinting
* Removing Cython builds for mac until we can build universal2 wheels for arm M1 macs

Version 6.1.0
-------------

* Adding Python 3.11 support
* Adding #195 box_from_string function (thanks to Marcelo Huerta)
* Changing the deprecated ``toml`` package with modern ``tomllib``, ``tomli`` and ``tomli-w`` usage (thanks to Michał Górny)
* Fixing mypy __ior__ type (thanks to Jacob Hayes)
* Fixing line endings with a pre-commit update
* Fixing BoxList was using old style of `super` in internal code usage

Version 6.0.2
-------------

* Fixing that the typing `pyi` files were not included in the manifest (thanks to Julian Torres)

Version 6.0.1
-------------

* Fixing #218 Box dots would not raise KeyError on bad key (thanks to Cliff Wells)
* Fixing #217 wording in readme overview needed updated (thanks to Julie Jones)

Version 6.0.0
-------------

* Adding Cython support to greatly speed up normal Box operations on supported systems
* Adding #161 support for access box dots with `get` and checking with `in` (thanks to scott-createplay)
* Adding #183 support for all allowed character sets (thanks to Giulio Malventi)
* Adding #196 support for sliceable boxes (thanks to Dias)
* Adding #164 default_box_create_on_get toggle to disable setting box variable on get request (thanks to ipcoder)
* Changing #208 __repr__ to produce `eval`-able text (thanks to Jeff Robbins)
* Changing #215 support ruamel.yaml new syntax (thanks to Ivan Pepelnjak)
* Changing `update` and `merge_update` to not use a keyword that could cause issues in rare circumstances
* Changing internal `_safe_key` logic to be twice as fast
* Removing support for ruamel.yaml < 0.17

Version 5.4.1
-------------

* Fixing #205 setdefault behavior with box_dots (thanks to  Ivan Pepelnjak)

Version 5.4.0
-------------

* Adding py.typed for mypy support (thanks to Dominic)
* Adding testing for Python 3.10-dev
* Fixing #189 by adding mappings for mypy
* Fixing setdefault behavior with box_dots (thanks to ipcoder)
* Changing #193 how magic methods are handled with default_box (thanks to Rexbard)


Version 5.3.0
-------------

* Adding support for functions to box_recast (thanks to Jacob Hayes)
* Adding #181 support for extending or adding new items to list during `merge_update`  (thanks to Marcos Dione)
* Fixing maintain stacktrace cause for BoxKeyError and BoxValueError (thanks to Jacob Hayes)
* Fixing #177 that emtpy yaml files raised errors instead of returning empty objects (thanks to Tim Schwenke)
* Fixing #171 that `popitems` wasn't first checking if box was frozen (thanks to Varun Madiath)
* Changing all files to LF line endings
* Removing duplicate `box_recast` calls (thanks to Jacob Hayes)
* Removing coveralls code coverage, due to repeated issues with service

Version 5.2.0
-------------

* Adding checks for frozen boxes to `pop`, `popitem` and `clear` (thanks to Varun Madiath)
* Fixing requirements-test.txt (thanks to Fabian Affolter)
* Fixing Flake8 conflicts with black (thanks to Varun Madiath)
* Fixing coveralls update (thanks to Varun Madiath)

Version 5.1.1
-------------

* Adding testing for Python 3.9
* Fixing #165 `box_dots` to work with `default_box`

Version 5.1.0
-------------

* Adding #152 `dotted` option for `items` function (thanks to ipcoder)
* Fixing #157 bug in box.set_default where value is dictionary, return the internal value and not detached temporary (thanks to Noam Graetz)
* Removing warnings on import if optional libraries are missing

Version 5.0.1
-------------

* Fixing #155 default box saving internal method calls and restricted options (thanks to Marcelo Huerta)

Version 5.0.0
-------------

* Adding support for msgpack converters `to_msgpack` and `from_msgpack`
* Adding #144 support for comparision of `Box` to other boxes or dicts via the `-` sub operator (thanks to Hitz)
* Adding support to `|` union boxes like will come default in Python 3.9 from PEP 0584
* Adding `mypy` type checking, `black` formatting and other checks on commit
* Adding #148 new parameter `box_class` for cleaner inheritance (thanks to David Aronchick)
* Adding #152 `dotted` option for `keys` method to return box_dots style keys (thanks to ipcoder)
* Fixing box_dots to properly delete items from lists
* Fixing box_dots to properly find items with dots in their key
* Fixing that recast of subclassses of `Box` or `BoxList` were not fed box properties (thanks to Alexander Kapustin)
* Changing #150 that sub boxes are always created to properly propagate settings and copy objects (thanks to ipcoder)
* Changing #67 that default_box will not raise key errors on `pop` (thanks to Patrock)
* Changing `to_csv` and `from_csv` to have same string and filename options as all other transforms
* Changing #127 back to no required external imports, instead have extra requires like [all] (thanks to wim glenn)
* Changing from putting all details in README.rst to a github wiki at https://github.com/cdgriffith/Box/wiki
* Changing `BoxList.box_class` to be stored in `BoxList.box_options` dict as `box_class`
* Changing `del` will raise `BoxKeyError`, subclass of both `KeyError` and `BoxError`
* Removing support for single level circular references
* Removing readthedocs generation
* Removing overrides for `keys`, `values` and `items` which will return views again

Version 4.2.3
-------------

* Fixing README.md example #149 (thanks to J Alan Brogan)
* Changing `protected_keys` to remove magic methods from dict #146 (thanks to Krishna Penukonda)

Version 4.2.2
-------------

* Fixing `default_box` doesn't first look for safe attributes before falling back to default (thanks to Pymancer)
* Changing from TravisCI to Github Actions
* Changing that due to `default_box` fix, `pop` or `del` no longer raise BoxKeyErrors on missing items (UNCAUGHT BUG)

Version 4.2.1
-------------

* Fixing uncaught print statement (thanks to Bruno Rocha)
* Fixing old references to `box_it_up` in the documentation


Version 4.2.0
-------------

* Adding optimizations for speed ups to creation and inserts
* Adding internal record of safe attributes for faster lookups, increases memory footprint for speed (thanks to Jonas Irgens Kylling)
* Adding all additional methods specific to `Box` as protected keys
* Fixing `merge_update` from incorrectly calling `__setattr__` which was causing a huge slowdown (thanks to Jonas Irgens Kylling)
* Fixing `copy` and `__copy__` not copying box options


Version 4.1.0
-------------

* Adding support for list traversal with `box_dots` (thanks to Lei)
* Adding `BoxWarning` class to allow for the clean suppression of warnings
* Fixing default_box_attr to accept items that evaluate to `None` (thanks to Wenbo Zhao and Yordan Ivanov)
* Fixing `BoxList` to properly send internal box options down into new lists
* Fixing issues with conversion and camel killer boxes not being set properly on insert
* Changing default_box to set objects in box on lookup
* Changing `camel_killer` to convert items on insert, which will change the keys when converted back to dict unlike before
* Fallback to `PyYAML` if `ruamel.yaml` is not detected (thanks to wim glenn)
* Removing official support for `pypy` as it's pickling behavior is not the same as CPython
* Removing internal __box_heritage as it was no longer needed due to behavior update

Version 4.0.4
-------------

* Fixing `get` to return None when not using default box (thanks to Jeremiah Lowin)

Version 4.0.3
-------------

* Fixing non-string keys breaking when box_dots is enabled (thanks to Marcelo Huerta)

Version 4.0.2
-------------

* Fixing converters to properly pass through new box arguments (thanks to Marcelo Huerta)

Version 4.0.1
-------------

* Fixing setup.py for release
* Fixing documentation link

Version 4.0.0
-------------

* Adding support for retrieving items via dot notation in keys
* Adding `box_from_file` helper function
* Adding merge_update that acts like previous Box magic update
* Adding support to `+` boxes together
* Adding default_box now can support expanding on `None` placeholders (thanks to Harun Tuncay and Jeremiah Lowin)
* Adding ability to recast specified fields (thanks to Steven McGrath)
* Adding to_csv and from_csv capability for BoxList objects (thanks to Jiuli Gao)
* Changing layout of project to be more object specific
* Changing update to act like normal dict update
* Changing to 120 line character limit
* Changing how `safe_attr` handles unsafe characters
* Changing all exceptions to be bases of BoxError so can always be caught with that base exception
* Changing delete to also access converted keys (thanks to iordanivanov)
* Changing from `PyYAML` to `ruamel.yaml` as default yaml import, aka yaml version default is 1.2 instead of 1.1
* Removing `ordered_box` as Python 3.6+ is ordered by default
* Removing `BoxObject` in favor of it being another module

Version 3.4.6
-------------

* Fixing allowing frozen boxes to be deep copyable (thanks to jandelgado)

Version 3.4.5
-------------

* Fixing update does not convert new sub dictionaries or lists (thanks to Michael Stella)
* Changing update to work as it used to with sub merging until major release

Version 3.4.4
-------------

* Fixing pop not properly resetting box_heritage (thanks to Jeremiah Lowin)

Version 3.4.3
-------------

* Fixing propagation of box options when adding a new list via setdefault (thanks to Stretch)
* Fixing update does not keep box_intact_types (thanks to pwwang)
* Fixing update to operate the same way as a normal dictionary (thanks to Craig Quiter)
* Fixing deepcopy not copying box options (thanks to Nikolay Stanishev)

Version 3.4.2
-------------

* Adding license, changes and authors files to source distribution

Version 3.4.1
-------------

* Fixing copy of inherited classes (thanks to pwwang)
* Fixing `get` when used with default_box

Version 3.4.0
-------------

* Adding `box_intact_types` that allows preservation of selected object types (thanks to pwwang)
* Adding limitations section to readme

Version 3.3.0
-------------

* Adding `BoxObject` (thanks to Brandon Gomes)

Version 3.2.4
-------------

* Fixing recursion issue #68 when using setdefault (thanks to sdementen)
* Fixing ordered_box would make 'ordered_box_values' internal helper as key in sub boxes

Version 3.2.3
-------------

* Fixing pickling with default box (thanks to sdementen)

Version 3.2.2
-------------

* Adding hash abilities to new frozen BoxList
* Fixing hashing returned unpredictable values (thanks to cebaa)
* Fixing update to not handle protected words correctly (thanks to deluxghost)
* Removing non-collection support for mapping and callable identification

Version 3.2.1
-------------

* Fixing pickling on python 3.7 (thanks to Martijn Pieters)
* Fixing rumel loader error (thanks to richieadler)
* Fixing frozen_box does not freeze the outermost BoxList (thanks to V.Anh Tran)

Version 3.2.0
-------------

* Adding `ordered_box` option to keep key order based on insertion (thanks to pwwang)
* Adding custom `__iter__`, `__revered__`, `pop`, `popitems`
* Fixing ordering of camel_case_killer vs default_box (thanks to Matan Rosenberg)
* Fixing non string keys not being supported correctly (thanks to Matt Wisniewski)

Version 3.1.1
-------------

* Fixing `__contains__` (thanks to Jiang Chen)
* Fixing `get` could return non box objects

Version 3.1.0
-------------

* Adding `copy` and `deepcopy` support that with return a Box object
* Adding support for customizable safe attr replacement
* Adding custom error for missing keys
* Changing that for this 3.x release, 2.6 support exists
* Fixing that a recursion loop could occur if `_box_config` was somehow removed
* Fixing pickling

Version 3.0.1
-------------

* Fixing first level recursion errors
* Fixing spelling mistakes (thanks to John Benediktsson)
* Fixing that list insert of lists did not use the original list but create an empty one

Version 3.0.0
-------------

* Adding default object abilities with `default_box` and `default_box_attr` kwargs
* Adding `from_json` and `from_yaml` functions to both `Box` and `BoxList`
* Adding `frozen_box` option
* Adding `BoxError` exception for custom errors
* Adding `conversion_box` to automatically try to find matching attributes
* Adding `camel_killer_box` that converts CamelCaseKeys to camel_case_keys
* Adding `SBox` that has `json` and `yaml` properties that map to default `to_json()` and `to_yaml()`
* Adding `box_it_up` property that will make sure all boxes are created and populated like previous version
* Adding `modify_tuples_box` option to recreate tuples with Boxes instead of dicts
* Adding `to_json` and `to_yaml` for `BoxList`
* Changing how the Box object works, to conversion on extraction
* Removing `__call__` for compatibly with django and to make more like dict object
* Removing support for python 2.6
* Removing `LightBox`
* Removing default indent for `to_json`

Version 2.2.0
-------------

* Adding support for `ruamel.yaml` (Thanks to Alexandre Decan)
* Adding Contributing and Authors files

Version 2.1.0
-------------

* Adding `.update` and `.set_default` functionality
* Adding `dir` support

Version 2.0.0
-------------

* Adding `BoxList` to allow for any `Box` to be recursively added to lists as well
* Adding `to_json` and `to_yaml` functions
* Changing `Box` original functionality to `LightBox`, `Box` now searches lists
* Changing `Box` callable to return keys, not values, and they are sorted
* Removing `tree_view` as near same can be seen with YAML


Version 1.0.0
-------------

* Initial release, copy from `reusables.Namespace`
* Original creation, 2\13\2014
