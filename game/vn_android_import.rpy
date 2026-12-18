init python:
    # Android: import translation JSONs through the system folder picker.
    #
    # Modern Android (11+) blocks file-manager and USB access to
    # Android/data/<package>/, so the user cannot drop files into the
    # translations folder directly. Instead the game opens the system
    # folder picker (ACTION_OPEN_DOCUMENT_TREE); the user chooses a
    # folder holding translation JSONs (Downloads, Telegram, Drive...),
    # and the game copies every .json in it into its own translations
    # folder and reloads the map. One tap imports a whole pack instead
    # of picking files one by one.
    #
    # Mechanism: Ren'Py's PythonSDLActivity stores the result of any
    # startActivityForResult in the public fields
    # mActivityResultRequestCode / mActivityResultResultCode /
    # mActivityResultResultData, so the picker is launched from the main
    # thread and a worker thread polls those fields until the answer
    # arrives, then lists the folder's children through the
    # ContentResolver (DocumentsContract) and reads each JSON.
    # NOTE: the activity class is PythonSDLActivity (org.renpy.android);
    # there is no org.renpy.android.PythonActivity in Ren'Py 8.6.2 RAPT.

    _VN_IMPORT_REQUEST_CODE = 0xF601

    def _vn_import_activity():
        # The running Android activity, or None off Android / on failure.
        try:
            from jnius import autoclass
            return autoclass("org.renpy.android.PythonSDLActivity").mActivity
        except Exception:
            return None

    def _vn_import_read_bytes(content_resolver, uri):
        # All bytes of a Uri, or (None, error) on failure. Returns the
        # UTF-8 bytes of the file (JSON is text, so re-encoding is safe).
        # Two OEM pitfalls handled here: a file:// Uri (some Chinese
        # file managers return one instead of content://) is read straight
        # from the filesystem, and the content is read with a
        # BufferedReader, which works on every API level (InputStream.
        # transferTo needs API 26+).
        try:
            scheme = uri.getScheme()
        except Exception:
            scheme = None
        if scheme == "file":
            try:
                path = uri.getPath()
                with open(path, "rb") as f:
                    return f.read(), None
            except Exception as e:
                return None, "file path: %s" % e
        try:
            from jnius import autoclass
            stream = content_resolver.openInputStream(uri)
        except Exception as e:
            return None, "open (%s): %s" % (scheme, e)
        if stream is None:
            return None, "open returned nothing (%s)" % scheme
        try:
            reader = autoclass("java.io.BufferedReader")(
                autoclass("java.io.InputStreamReader")(stream, "UTF-8"))
            sb = autoclass("java.lang.StringBuilder")()
            try:
                line = reader.readLine()
                while line is not None:
                    sb.append(line)
                    sb.append("\n")
                    line = reader.readLine()
            finally:
                try:
                    reader.close()
                except Exception:
                    pass
            text = str(sb.toString())
            if text.startswith("\ufeff"):
                text = text[1:]
            return text.encode("utf-8"), None
        except Exception as e:
            return None, "read (%s): %s" % (scheme, e)
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def _vn_import_derive_name(data, display_name):
        # A safe file name for the imported translation. Prefer the name
        # the picker reported; otherwise derive texts_<warId>_ru.json from
        # a nested {warId: {...}} file, else a timestamped fallback.
        import re as _re
        if display_name:
            name = _re.sub(r"[^A-Za-z0-9_.\-]+", "_", display_name).strip("._")
            if name:
                if not name.lower().endswith(".json"):
                    name += ".json"
                return name
        if isinstance(data, _builtins.dict):
            for key in data.keys():
                m = _re.search(r"\d+", str(key))
                if m:
                    return "texts_%s_ru.json" % m.group(0)
        import time as _time
        return "texts_imported_%d.json" % int(_time.time())

    def _vn_import_validate(data):
        # True when the JSON looks like a translation file: either nested
        # {warId: {L-id: RU}} or flat {L-id: RU}.
        if not isinstance(data, _builtins.dict) or not data:
            return False
        for value in data.values():
            if isinstance(value, _builtins.dict):
                return all(isinstance(v, _builtins.str) for v in value.values())
            if isinstance(value, _builtins.str):
                return True
        return False

    def _vn_import_list_tree_json(content_resolver, tree_uri):
        # [(display_name, document_uri)] for the .json children of a
        # picked folder (ACTION_OPEN_DOCUMENT_TREE result). Lists the
        # tree via DocumentsContract; a child that cannot be listed is
        # skipped rather than failing the whole import.
        try:
            from jnius import autoclass
            docs = autoclass("android.provider.DocumentsContract")
            # Document is a NESTED class: pyjnius exposes it only under its
            # binary name with '$'. docs.Document does not exist and raised
            # "type object 'android.provider.DocumentsContract' has no
            # attribute 'Document'", which broke the whole folder import.
            doc_cls = autoclass("android.provider.DocumentsContract$Document")
            tree_id = docs.getTreeDocumentId(tree_uri)
            children_uri = docs.buildChildDocumentsUriUsingTree(tree_uri, tree_id)
            projection = [doc_cls.COLUMN_DOCUMENT_ID,
                          doc_cls.COLUMN_DISPLAY_NAME,
                          doc_cls.COLUMN_MIME_TYPE]
            cursor = content_resolver.query(children_uri, projection, None, None, None)
            if cursor is None:
                return [], "could not list the folder"
            out = []
            try:
                id_idx = cursor.getColumnIndex(doc_cls.COLUMN_DOCUMENT_ID)
                name_idx = cursor.getColumnIndex(doc_cls.COLUMN_DISPLAY_NAME)
                if not cursor.moveToFirst():
                    return [], None
                while True:
                    try:
                        doc_id = cursor.getString(id_idx)
                        name = cursor.getString(name_idx) or ""
                    except Exception:
                        doc_id, name = None, ""
                    if doc_id and name.lower().endswith(".json"):
                        try:
                            doc_uri = docs.buildDocumentUriUsingTree(tree_uri, doc_id)
                        except Exception:
                            doc_uri = None
                        if doc_uri is not None:
                            out.append((name, doc_uri))
                    if not cursor.moveToNext():
                        break
            finally:
                cursor.close()
            return out, None
        except Exception as e:
            return [], "list folder: %s" % e

    def _vn_import_poll(activity):
        # Worker thread: wait for the picker's answer, then import the file.
        import json as _json
        import os as _os
        import time as _time
        try:
            from jnius import autoclass
            activity_cls = autoclass("android.app.Activity")
            result_ok = int(activity_cls.RESULT_OK)
        except Exception:
            result_ok = -1
        # The picker is modal; give the user up to 10 minutes.
        deadline = _time.time() + 600.0
        while _time.time() < deadline:
            try:
                if int(activity.mActivityResultRequestCode) == _VN_IMPORT_REQUEST_CODE:
                    break
            except Exception:
                pass
            _time.sleep(0.2)
        else:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "Import timed out."
            return
        try:
            result_code = int(activity.mActivityResultResultCode)
            result_data = activity.mActivityResultResultData
        except Exception:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "Could not read the picker result."
            return
        if result_code != result_ok or result_data is None:
            renpy.store.vn_import_status = "cancelled"
            renpy.store.vn_import_message = "Import cancelled."
            return
        try:
            uri = result_data.getData()
        except Exception:
            uri = None
        if uri is None:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "No folder was chosen."
            return
        try:
            content_resolver = activity.getContentResolver()
        except Exception:
            content_resolver = None
        if content_resolver is None:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "Could not open the folder."
            return
        # Keep read access to the picked folder for this import. Best
        # effort: some ROMs refuse the persistable grant, and the import
        # still works without it while the picker result is fresh.
        try:
            from jnius import autoclass
            intent_cls = autoclass("android.content.Intent")
            activity.takePersistableUriPermission(
                uri, intent_cls.FLAG_GRANT_READ_URI_PERMISSION)
        except Exception:
            pass
        children, list_err = _vn_import_list_tree_json(content_resolver, uri)
        if list_err:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "Could not read the folder. %s" % list_err
            return
        if not children:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "No .json files in the chosen folder."
            return
        trans_dir = _vn_android_translations_dir()
        if not trans_dir:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "Translations folder is not available."
            return
        imported = []
        skipped = []
        try:
            _os.makedirs(trans_dir, exist_ok=True)
        except Exception as e:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "Could not open the translations folder: %s" % e
            return
        for display_name, doc_uri in children:
            raw, read_err = _vn_import_read_bytes(content_resolver, doc_uri)
            if not raw:
                skipped.append(display_name)
                continue
            try:
                data = _json.loads(raw.decode("utf-8"))
            except Exception:
                skipped.append(display_name)
                continue
            if not _vn_import_validate(data):
                skipped.append(display_name)
                continue
            try:
                name = _vn_import_derive_name(data, display_name)
                with open(_os.path.join(trans_dir, name), "wb") as f:
                    f.write(raw)
                imported.append(name)
            except Exception:
                skipped.append(display_name)
        # Drop the cached map so the next line is translated from the new files.
        global _vn_translation_map
        _vn_translation_map = None
        # And the war-list RU badges, so the new wars show their RU mark.
        try:
            vn_clear_ru_war_cache()
        except Exception:
            pass
        if imported:
            renpy.store.vn_import_status = "done"
            msg = "Imported %d file(s): %s." % (len(imported), ", ".join(imported[:5]))
            if len(imported) > 5:
                msg += " (+%d more)" % (len(imported) - 5)
            if skipped:
                msg += " Skipped %d (not a translation file)." % len(skipped)
            msg += " Translations apply to new lines."
            renpy.store.vn_import_message = msg
        else:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "No translation files in the folder (%d .json skipped)." % len(skipped)

    def vn_android_import_translation():
        """Open the system folder picker to import translation JSONs.

        Android only; on PC this just reports that it is unavailable.
        Returns immediately -- the picker answer is handled by a worker
        thread that sets vn_import_status / vn_import_message.
        """
        activity = _vn_import_activity()
        if activity is None:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "Import is only available on Android."
            return
        renpy.store.vn_import_status = "picking"
        renpy.store.vn_import_message = "Choose a folder with translation files..."
        try:
            from jnius import autoclass
            intent_cls = autoclass("android.content.Intent")
            intent = intent_cls(intent_cls.ACTION_OPEN_DOCUMENT_TREE)
            # Explicit read grant: some OEM pickers (notably on Chinese
            # ROMs) do not attach the grant to the tree picker by
            # themselves, and openInputStream then fails with a security
            # error. Persistable so the grant survives the picker returning.
            try:
                intent.addFlags(intent_cls.FLAG_GRANT_READ_URI_PERMISSION
                    | intent_cls.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
            except Exception:
                pass
            # Clear any stale answer from a previous pick.
            try:
                activity.mActivityResultRequestCode = -1
                activity.mActivityResultResultCode = 0
                activity.mActivityResultResultData = None
            except Exception:
                pass
            activity.startActivityForResult(intent, _VN_IMPORT_REQUEST_CODE)
        except Exception as e:
            renpy.store.vn_import_status = "error"
            renpy.store.vn_import_message = "Could not open the file picker: %s" % e
            return
        renpy.invoke_in_thread(_vn_import_poll, activity)

# Status of the last import, shown in Settings.
default vn_import_status = "idle"
default vn_import_message = ""
