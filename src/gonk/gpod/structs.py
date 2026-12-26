"""ctypes mirrors of the public structs in libgpod 0.8.3's itdb.h.

Fields keep the header's names and order, because ctypes derives each offset from them.
tests/test_struct_layout.py checks the result against the real header.

`gchar *` fields are c_void_p rather than c_char_p: libgpod frees these strings with g_free,
and c_char_p would let a Python-owned bytes object be assigned to one by accident.

Itdb_Device has no mirror because itdb.h keeps it opaque.
"""

from ctypes import (
    POINTER,
    Structure,
    c_double,
    c_float,
    c_int,
    c_int16,
    c_int32,
    c_int64,
    c_time_t,
    c_uint8,
    c_uint16,
    c_uint32,
    c_uint64,
    c_void_p,
)


class GList(Structure):
    pass


# Assigned after the class exists because a list node points to other nodes.
GList._fields_ = [
    ("data", c_void_p),
    ("next", POINTER(GList)),
    ("prev", POINTER(GList)),
]


class GError(Structure):
    _fields_ = [
        ("domain", c_uint32),
        ("code", c_int),
        ("message", c_void_p),
    ]


class Itdb_IpodInfo(Structure):
    _fields_ = [
        ("model_number", c_void_p),
        ("capacity", c_double),
        ("ipod_model", c_int),
        ("ipod_generation", c_int),
        ("musicdirs", c_uint32),
        ("reserved_int1", c_int32),
        ("reserved_int2", c_int32),
        ("reserved1", c_void_p),
        ("reserved2", c_void_p),
    ]


class Itdb_Chapter(Structure):
    _fields_ = [
        ("startpos", c_uint32),
        ("chaptertitle", c_void_p),
        ("reserved_int1", c_int32),
        ("reserved_int2", c_int32),
        ("reserved1", c_void_p),
        ("reserved2", c_void_p),
    ]


class Itdb_Chapterdata(Structure):
    _fields_ = [
        ("chapters", POINTER(GList)),
        ("unk024", c_uint32),
        ("unk028", c_uint32),
        ("unk032", c_uint32),
        ("reserved_int1", c_int32),
        ("reserved_int2", c_int32),
        ("reserved1", c_void_p),
        ("reserved2", c_void_p),
    ]


class Itdb_SPLRule(Structure):
    _fields_ = [
        ("field", c_uint32),
        ("action", c_uint32),
        ("string", c_void_p),
        ("fromvalue", c_uint64),
        ("fromdate", c_int64),
        ("fromunits", c_uint64),
        ("tovalue", c_uint64),
        ("todate", c_int64),
        ("tounits", c_uint64),
        ("unk052", c_uint32),
        ("unk056", c_uint32),
        ("unk060", c_uint32),
        ("unk064", c_uint32),
        ("unk068", c_uint32),
        ("reserved_int1", c_int32),
        ("reserved_int2", c_int32),
        ("reserved1", c_void_p),
        ("reserved2", c_void_p),
    ]


class Itdb_SPLPref(Structure):
    _fields_ = [
        ("liveupdate", c_uint8),
        ("checkrules", c_uint8),
        ("checklimits", c_uint8),
        ("limittype", c_uint32),
        ("limitsort", c_uint32),
        ("limitvalue", c_uint32),
        ("matchcheckedonly", c_uint8),
        ("reserved_int1", c_int32),
        ("reserved_int2", c_int32),
        ("reserved1", c_void_p),
        ("reserved2", c_void_p),
    ]


class Itdb_SPLRules(Structure):
    _fields_ = [
        ("unk004", c_uint32),
        ("match_operator", c_uint32),
        ("rules", POINTER(GList)),
        ("reserved_int1", c_int32),
        ("reserved_int2", c_int32),
        ("reserved1", c_void_p),
        ("reserved2", c_void_p),
    ]


class Itdb_iTunesDB(Structure):
    _fields_ = [
        ("tracks", POINTER(GList)),
        ("playlists", POINTER(GList)),
        ("filename", c_void_p),
        ("device", c_void_p),
        ("version", c_uint32),
        ("id", c_uint64),
        ("tzoffset", c_int32),
        ("reserved_int2", c_int32),
        ("priv", c_void_p),
        ("reserved2", c_void_p),
        ("usertype", c_uint64),
        ("userdata", c_void_p),
        ("userdata_duplicate", c_void_p),
        ("userdata_destroy", c_void_p),
    ]


class Itdb_Playlist(Structure):
    _fields_ = [
        ("itdb", c_void_p),
        ("name", c_void_p),
        ("type", c_uint8),
        ("flag1", c_uint8),
        ("flag2", c_uint8),
        ("flag3", c_uint8),
        ("num", c_int),
        ("members", POINTER(GList)),
        ("is_spl", c_int),
        ("timestamp", c_time_t),
        ("id", c_uint64),
        ("sortorder", c_uint32),
        ("podcastflag", c_uint32),
        ("splpref", Itdb_SPLPref),
        ("splrules", Itdb_SPLRules),
        ("reserved100", c_void_p),
        ("reserved101", c_void_p),
        ("reserved_int1", c_int32),
        ("reserved_int2", c_int32),
        ("priv", c_void_p),
        ("reserved2", c_void_p),
        ("usertype", c_uint64),
        ("userdata", c_void_p),
        ("userdata_duplicate", c_void_p),
        ("userdata_destroy", c_void_p),
    ]


class Itdb_Track(Structure):
    _fields_ = [
        ("itdb", c_void_p),
        ("title", c_void_p),
        ("ipod_path", c_void_p),
        ("album", c_void_p),
        ("artist", c_void_p),
        ("genre", c_void_p),
        ("filetype", c_void_p),
        ("comment", c_void_p),
        ("category", c_void_p),
        ("composer", c_void_p),
        ("grouping", c_void_p),
        ("description", c_void_p),
        ("podcasturl", c_void_p),
        ("podcastrss", c_void_p),
        ("chapterdata", c_void_p),
        ("subtitle", c_void_p),
        ("tvshow", c_void_p),
        ("tvepisode", c_void_p),
        ("tvnetwork", c_void_p),
        ("albumartist", c_void_p),
        ("keywords", c_void_p),
        ("sort_artist", c_void_p),
        ("sort_title", c_void_p),
        ("sort_album", c_void_p),
        ("sort_albumartist", c_void_p),
        ("sort_composer", c_void_p),
        ("sort_tvshow", c_void_p),
        ("id", c_uint32),
        ("size", c_uint32),
        ("tracklen", c_int32),
        ("cd_nr", c_int32),
        ("cds", c_int32),
        ("track_nr", c_int32),
        ("tracks", c_int32),
        ("bitrate", c_int32),
        ("samplerate", c_uint16),
        ("samplerate_low", c_uint16),
        ("year", c_int32),
        ("volume", c_int32),
        ("soundcheck", c_uint32),
        ("time_added", c_time_t),
        ("time_modified", c_time_t),
        ("time_played", c_time_t),
        ("bookmark_time", c_uint32),
        ("rating", c_uint32),
        ("playcount", c_uint32),
        ("playcount2", c_uint32),
        ("recent_playcount", c_uint32),
        ("transferred", c_int),
        ("BPM", c_int16),
        ("app_rating", c_uint8),
        ("type1", c_uint8),
        ("type2", c_uint8),
        ("compilation", c_uint8),
        ("starttime", c_uint32),
        ("stoptime", c_uint32),
        ("checked", c_uint8),
        ("dbid", c_uint64),
        ("drm_userid", c_uint32),
        ("visible", c_uint32),
        ("filetype_marker", c_uint32),
        ("artwork_count", c_uint16),
        ("artwork_size", c_uint32),
        ("samplerate2", c_float),
        ("unk126", c_uint16),
        ("unk132", c_uint32),
        ("time_released", c_time_t),
        ("unk144", c_uint16),
        ("explicit_flag", c_uint16),
        ("unk148", c_uint32),
        ("unk152", c_uint32),
        ("skipcount", c_uint32),
        ("recent_skipcount", c_uint32),
        ("last_skipped", c_uint32),
        ("has_artwork", c_uint8),
        ("skip_when_shuffling", c_uint8),
        ("remember_playback_position", c_uint8),
        ("flag4", c_uint8),
        ("dbid2", c_uint64),
        ("lyrics_flag", c_uint8),
        ("movie_flag", c_uint8),
        ("mark_unplayed", c_uint8),
        ("unk179", c_uint8),
        ("unk180", c_uint32),
        ("pregap", c_uint32),
        ("samplecount", c_uint64),
        ("unk196", c_uint32),
        ("postgap", c_uint32),
        ("unk204", c_uint32),
        ("mediatype", c_uint32),
        ("season_nr", c_uint32),
        ("episode_nr", c_uint32),
        ("unk220", c_uint32),
        ("unk224", c_uint32),
        ("unk228", c_uint32),
        ("unk232", c_uint32),
        ("unk236", c_uint32),
        ("unk240", c_uint32),
        ("unk244", c_uint32),
        ("gapless_data", c_uint32),
        ("unk252", c_uint32),
        ("gapless_track_flag", c_uint16),
        ("gapless_album_flag", c_uint16),
        ("obsolete", c_uint16),
        ("artwork", c_void_p),
        ("mhii_link", c_uint32),
        ("reserved_int1", c_int32),
        ("reserved_int2", c_int32),
        ("reserved_int3", c_int32),
        ("reserved_int4", c_int32),
        ("reserved_int5", c_int32),
        ("reserved_int6", c_int32),
        ("priv", c_void_p),
        ("reserved2", c_void_p),
        ("reserved3", c_void_p),
        ("reserved4", c_void_p),
        ("reserved5", c_void_p),
        ("reserved6", c_void_p),
        ("usertype", c_uint64),
        ("userdata", c_void_p),
        ("userdata_duplicate", c_void_p),
        ("userdata_destroy", c_void_p),
    ]
