|BuildStatus| |License|

|BoxImage|

.. code:: python

        from box import Box

        movie_box = Box({ "Robin Hood: Men in Tights": { "imdb stars": 6.7, "length": 104 } })

        movie_box.Robin_Hood_Men_in_Tights.imdb_stars
        # 6.7


Box will automatically make otherwise inaccessible keys safe to access as an attribute.
You can always pass `conversion_box=False` to `Box` to disable that behavior.
Also, all new dict and lists added to a Box or BoxList object are converted automatically.

There are over a half dozen ways to customize your Box and make it work for you.

Check out the `Box github wiki <https://github.com/cdgriffith/Box/wiki>`_ for more details and examples!

Install
=======

**Version Pin Your Box!**

If you aren't in the habit of version pinning your libraries, it will eventually bite you.
Box has a `list of breaking changes <https://github.com/cdgriffith/Box/wiki/Major-Version-Breaking-Changes>`_ between major versions you should always check out before updating.

requirements.txt
----------------

.. code:: text

        python-box[all]~=9.0

Large API changes only occur between major versions, so it is best to use
`Compatible release <https://www.python.org/dev/peps/pep-0440/#compatible-release>`_ matching using the `~=` clause.
Minor and patch versions can still change behavior to fix a bug, these are listed under "Behavior changes" or
"Breaking changes" in the `changelog <https://github.com/cdgriffith/Box/blob/master/CHANGES.rst>`_.

Install from command line
-------------------------

.. code:: bash

        python -m pip install --upgrade pip
        pip install "python-box[all]~=9.0" --upgrade

Install with selected dependencies
----------------------------------

Box does not install external dependencies such as yaml and toml writers. Instead you can specify which you want,
for example, `[all]` is shorthand for:

.. code:: bash

        pip install "python-box[ruamel.yaml,toml,msgpack]~=9.0" --upgrade

But you can also sub out `ruamel.yaml` for `PyYAML`. The ``toml`` extra installs ``tomli-w`` to write TOML, which is
read without any extra package. Without ``tomli-w``, Box uses the older ``toml`` package if it is installed.
The TOON converters need the ``toon`` extra, which is not part of `[all]`.

Check out `more details <https://github.com/cdgriffith/Box/wiki/Installation>`_ on installation details.

Box 9 is tested on python 3.11+, if you are upgrading from previous versions, please look through
`any breaking changes and new features <https://github.com/cdgriffith/Box/wiki/Major-Version-Breaking-Changes>`_.

Optimized Version
-----------------

Box comes with Cython optimizations for major platforms by default.
Depending on the Python version, typical nested data loads 1.0 to 1.5 times as fast, and long lists of plain values
up to three times.

The optimized version is available for Linux (x86_64), Windows (x86_64) and macOS (Intel and Apple silicon).
On any other system `pip` installs the pure Python version without a warning, and you will need to do some extra
work to install the optimized version.
You will need python development files, system compiler, and the python packages `Cython`, `setuptools` and `wheel`.

**Linux Example:**

First make sure you have python development files installed (`python3-dev` or `python3-devel` in most repos).
You will then need `Cython`, `setuptools` and `wheel` installed and then install (or re-install with `--force`) `python-box`.
As Cython is not a build requirement, the build has to run without isolation so it can see your installed copy.
``--no-cache-dir`` keeps `pip` from using a pure Python version it built before.

.. code:: bash

        pip install Cython "setuptools>=77" wheel
        pip install "python-box[all]~=9.0" --upgrade --force --no-cache-dir --no-binary python-box --no-build-isolation

If you have any issues please open a github issue with the error you are experiencing!

Overview
========

`Box` is designed to be a near transparent drop in replacement for
dictionaries that adds dot notation access and other powerful features.

There are a lot of `types of boxes <https://github.com/cdgriffith/Box/wiki/Types-of-Boxes>`_
to customize it for your needs, as well as handy `converters <https://github.com/cdgriffith/Box/wiki/Converters>`_!

Keep in mind any sub dictionaries or ones set after initiation will be automatically converted to
a `Box` object, and lists will be converted to `BoxList`, all other objects, including tuples, stay intact.

Check out the `Quick Start <https://github.com/cdgriffith/Box/wiki/Quick-Start>`_ for more in depth details.

`Box` can be instantiated the same ways as `dict`.

.. code:: python

        Box({'data': 2, 'count': 5})
        Box(data=2, count=5)
        Box({'data': 2, 'count': 1}, count=5)
        Box([('data', 2), ('count', 5)])

        # All will create
        # Box({'data': 2, 'count': 5})

`Box` is a subclass of `dict` which overrides some base functionality to make
sure everything stored in the dict can be accessed as an attribute or key value.

.. code:: python

      small_box = Box({'data': 2, 'count': 5})
      small_box.data == small_box['data'] == getattr(small_box, 'data')

All dicts (and lists) added to a `Box` will be converted on insertion to a `Box` (or `BoxList`),
allowing for recursive dot notation access.

The `Box` gets its own copies of them, and so does a copy of a `Box`, so changing one does not change the other.
There are two exceptions, so that you can build a `Box` piece by piece. A `BoxList` that you assign directly stays the
same object, if it was made with the same options as the `Box`, or is empty and was made without any:

.. code:: python

        from box import Box, BoxList

        rows = BoxList()
        report = Box()
        report.rows = rows
        rows.append({'id': 1})
        report.rows[0].id  # 1

        backup = report.copy()
        report.rows.append({'id': 2})
        len(backup.rows)  # 1

And a `Box` that you assign, or append to a `BoxList`, is copied, but the copy shares its lists with yours if both have
the same options:

.. code:: python

        root, child = Box(name='root', children=[]), Box(name='child', children=[])
        root.children.append(child)
        child.children.append({'name': 'grandchild'})
        root.children[0].children[0].name  # 'grandchild'

        child.name = 'renamed'
        root.children[0].name  # 'child'

`Box` also includes helper functions to transform it back into a `dict`,
as well as into `JSON`, `YAML`, `TOML`, `TOON` or `msgpack` strings or files. A `BoxList` can also become `CSV`.

Restricting Attribute Assignment
--------------------------------

Use ``StrictBox`` to catch misspelled field names in attribute assignments.
Existing fields and their values remain mutable; add fields explicitly using
item assignment or dictionary methods such as ``update``.

.. code:: python

        from box import StrictBox

        settings = StrictBox(host="localhost", port=8000)
        settings.port = 8080
        settings.prot = 8080  # raises BoxKeyError
        settings["debug"] = False
        settings.debug = True

Nested dictionaries, including dictionaries inside lists, become ``StrictBox``
instances by default. Attribute aliases such as ``box.a_b`` for a key named
``"a b"`` still work. Copying, pickling and class methods such as
``StrictBox.from_json`` preserve the restrictions.

This does not validate a schema: deleting fields, adding them through dictionary
operations, and replacing a nested dictionary with different fields are allowed.
After deleting a field, reintroduce it through item assignment before using
attribute assignment again. ``box_class`` can select a different class for
nested dictionaries. The usual ``default_box`` lookup behavior still applies;
checking an attribute assignment never creates its missing destination.
Subclass property setters, other descriptors and ``_box_internal_attrs`` also retain their behavior.


Internal Attributes on Subclasses
---------------------------------

If you subclass `Box` and need attributes that are *not* part of the data (a source path, a cache, a
logger...), list their names in ``_box_internal_attrs``. Setting or deleting those names with attribute access
stores them on the instance, like a normal Python object, instead of in the dictionary.

.. code:: python

        from box import Box

        class Config(Box):
            _box_internal_attrs = ("source_path", "_cache")

            def __init__(self, *args, source_path=None, **kwargs):
                super().__init__(*args, **kwargs)
                self.source_path = source_path
                self._cache = {}

        c = Config({"name": "app"}, source_path="/etc/app.yml")
        c.source_path        # '/etc/app.yml'
        c.to_dict()          # {'name': 'app'}
        "source_path" in c   # False

Internal attributes are excluded from ``to_dict``, ``to_json``, ``to_yaml``, ``to_toml``, ``to_msgpack``, ``to_toon``,
``keys()``, iteration, ``in``, ``len``, equality and hashing. They survive ``pickle``, and are carried over by ``copy()``,
``copy.copy``, slices and operators (shared, shallow) and ``copy.deepcopy`` (deep copied). They can be set and deleted even
on a ``frozen_box``, since they are not data.

Things to keep in mind:

* A subclass of ``Config`` only lists its own additional names, those of ``Config`` still count. A single name can
  be given as a string.
* Nested boxes are created through your subclass (as `box_class` defaults to it), so every nested box gets its own fresh
  internal attributes from ``__init__``, they are not shared with the parent. A box that you assign or append is created
  again the same way, without the attributes it had. Pass ``box_intact_types=(Config,)`` to keep it as it is.
* A copy, a slice and the result of an operator are made without calling your ``__init__``, as ``copy.copy`` does for
  any object. They have the attributes of the original instead, also those of nested boxes and those that you don't
  list, and only share a dict, list or set if you list it. Otherwise it is copied, and so are those in it. What has to
  belong to one box alone, such as a helper that refers to it or a total of its items, goes into a ``property`` or
  ``functools.cached_property``. Each copy makes its own. ``copy.deepcopy`` raises ``TypeError`` for an attribute that
  it can't copy, such as a lock, ``copy()`` shares it. If your ``__setitem__`` saves every change, so does that of a
  copy, to the same place.
* Only attribute access is affected. ``c["source_path"]`` still refers to the dictionary data, and if a data key
  and an internal attribute share a name, attribute access returns the internal attribute.


Replacing Values in Tests
-------------------------

Replace keys, not attributes. ``monkeypatch.setitem`` of pytest and ``mock.patch.dict`` put the old value back after the
test. ``monkeypatch.setattr`` deletes the key instead (seen with pytest 9.2), as it only knows attributes that are stored
on the instance, and so does ``mock.patch.object`` with a ``default_box`` or a ``StrictBox``.

.. code:: python

        def test_port(monkeypatch):
            monkeypatch.setitem(settings.server, "port", 8080)


Data From Outside
-----------------

When you load data that you don't trust, such as a request or an uploaded file:

* Pass it as one argument, ``Box(data)``, not as keywords, ``Box(**data)``. Keywords with the name of a Box option,
  such as ``default_box``, set that option.
* Look up keys with brackets or ``get`` in security checks. ``box.is_admin`` also finds other spellings of the key, such
  as ``"is-admin"``. In a ``ConfigBox``, or with ``camel_killer_box``, brackets and ``get`` find some of them too.
* Load YAML with ``Box.from_yaml(text, ruamel_typ="safe")`` and limit its size. The default loader of ``ruamel.yaml``
  keeps comments, but a few dozen kilobytes can take it minutes.
* Aliases in YAML are copied out, so a small file can become a very large Box. ``from_yaml`` raises ``BoxError`` once
  they add more than a million items, which can already take a gigabyte of memory. Pass a lower ``max_alias_items`` if
  your files don't need that many.
* Every row of a CSV file gets all the columns of its first line, so 18 kilobytes with 3,000 columns and 3,000 short
  rows take a gigabyte in ``from_csv``. Look at the number of columns too, not only at the size.
* ``from_yaml`` doesn't run code from the document, unless you choose ``ruamel_typ="unsafe"`` or an unsafe ``Loader``
  of PyYAML. Never unpickle such data.
* Don't use ``box_dots`` and ``default_box`` together for it. A short key such as ``"a[300000000]"`` then creates a
  list that uses up the memory. With ``box_dots`` alone, a key such as ``"user.is_admin"`` changes the nested value, and
  ``"rows[9]"`` raises ``IndexError`` if the list is shorter.
* Broken data raises ``BoxError``, ``ValueError`` or an error of the parser, and ``RecursionError`` if it is nested
  hundreds of levels deep. The messages can quote the data, so be careful where you show or log them.

.. code:: python

        data = {"name": "eve", "default_box": True, "default_box_attr": "yes"}

        Box(**data).is_admin              # 'yes'
        Box(data).get("is_admin", False)  # False

        Box({"is-admin": True}).is_admin               # True
        Box({"is-admin": True}).get("is_admin", False) # False


Thanks
======

A huge thank you to everyone that has given features and feedback over the years to Box! Check out everyone that has contributed_.

A big thanks to Python Software Foundation, and PSF-Trademarks Committee, for official approval to use the Python logo on the `Box` logo!

Also special shout-out to PythonBytes_, who featured Box on their podcast.


License
=======

MIT License, Copyright (c) 2017-2026 Chris Griffith. See LICENSE_ file.


.. |BoxImage| image:: https://raw.githubusercontent.com/cdgriffith/Box/master/box_logo.png
   :target: https://github.com/cdgriffith/Box
.. |BuildStatus| image:: https://github.com/cdgriffith/Box/workflows/Tests/badge.svg?branch=master
   :target: https://github.com/cdgriffith/Box/actions?query=workflow%3ATests
.. |License| image:: https://img.shields.io/pypi/l/python-box.svg
   :target: https://pypi.python.org/pypi/python-box/

.. _PythonBytes: https://pythonbytes.fm/episodes/show/19/put-your-python-dictionaries-in-a-box-and-apparently-python-is-really-wanted
.. _contributed: AUTHORS.rst
.. _LICENSE: https://github.com/cdgriffith/Box/blob/master/LICENSE
