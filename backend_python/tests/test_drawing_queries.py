import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from app.schemas import MAX_DRAWING_VERTICES
from app.services.drawing_query import DrawingIntent, prepare_drawing_query
from app.services.query_service import MAX_ROWS


POINT = {"type": "Point", "coordinates": [-73.99, 40.73]}
LINE = {"type": "LineString", "coordinates": [[-73.99, 40.73], [-73.98, 40.74]]}
POLYGON = {
    "type": "Polygon",
    "coordinates": [[[-73.99, 40.73], [-73.98, 40.74], [-73.97, 40.73], [-73.99, 40.73]]],
}


def groq_response(intent):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(intent)))])


def mock_cursor(valid, columns=(), rows=()):
    cur = MagicMock()
    cur.fetchone.side_effect = [{"valid": valid}, {"QUERY PLAN": []}]
    cur.description = [SimpleNamespace(name=name) for name in columns]
    cur.fetchmany.return_value = rows
    conn = MagicMock()
    conn.transaction.return_value = nullcontext()
    conn.cursor.return_value = nullcontext(cur)
    return cur, nullcontext(conn)


@pytest.mark.parametrize(
    "drawing,question,intent,predicate,params_tail",
    [
        (POINT, "Muestra calles que intersectan el punto",
         {"layer": "streets", "operation": "intersects", "mode": "list"},
         "ST_Intersects", (MAX_ROWS + 1,)),
        (LINE, "Muestra estaciones a menos de 300 metros de esta línea",
         {"layer": "stations", "operation": "within_distance", "mode": "list", "distance_m": 300},
         "ST_DWithin", (300.0, MAX_ROWS + 1)),
        (POLYGON, "Cuenta barrios que intersectan el polígono",
         {"layer": "neighborhoods", "operation": "intersects", "mode": "count"},
         "ST_Intersects", ()),
    ],
)
def test_drawing_query_contract(drawing, question, intent, predicate, params_tail, query_client):
    spatial = intent["mode"] == "list"
    cur, connection = mock_cursor(
        True,
        ("gid", "geom") if spatial else ("total",),
        [{"gid": 1, "geom": POINT}] * (MAX_ROWS + 1) if spatial else [{"total": 3}],
    )
    with patch("app.services.groq_service.Groq") as groq, \
         patch("app.services.groq_service.settings.GROQ_API_KEY", "test-only"), \
         patch("app.services.query_service.get_db_connection", return_value=connection), \
         patch("app.main.generate_sql") as legacy_sql:
        completion = groq.return_value.chat.completions.create
        completion.return_value = groq_response(intent)
        response = query_client.post("/api/query", json={"geometry": drawing, "question": question})

    assert groq.call_args.kwargs["max_retries"] == 0
    assert groq.call_args.kwargs["timeout"] > 0
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["truncated"] is spatial
    assert data["isSpatial"] is spatial
    if spatial:
        assert data["geojson"]["features"][0]["geometry"] == POINT
        assert data["rowCount"] == MAX_ROWS
    else:
        assert data["data"] == [{"total": 3}]
        assert data["geojson"] is None
    legacy_sql.assert_not_called()
    messages = completion.call_args.kwargs["messages"]
    assert messages[-1] == {"role": "user", "content": question}
    assert "-73.99" not in json.dumps(messages)

    readonly, timeout, validation, explain, execution = cur.execute.call_args_list
    assert readonly.args == ("SET TRANSACTION READ ONLY",)
    assert "statement_timeout" in timeout.args[0]
    assert "ST_IsValid" in validation.args[0] and "ST_IsEmpty" in validation.args[0]
    assert "ST_Transform(geom, 26918)" in validation.args[0]
    sql, params = execution.args
    assert explain.args == ("EXPLAIN (FORMAT JSON) " + sql, params)
    assert validation.args[1] == params[:1]
    assert json.loads(params[0]) == drawing
    assert params[1:] == params_tail
    assert predicate in sql
    assert "ST_GeomFromGeoJSON(%s::text)" in sql
    assert "4326), 26918)" in sql
    assert "ST_Transform(t.geom, 4326)" in sql if spatial else "COUNT(*)" in sql
    assert "-73.99" not in sql
    assert data["sql"] == sql


@pytest.mark.parametrize("drawing", [
    {"type": "MultiPoint", "coordinates": [[-73.99, 40.73]]},
    {"type": "Point", "coordinates": [-73.99, 999]},
    {"type": "Point", "coordinates": [-73.99, float("inf")]},
    {"type": "Point", "coordinates": [True, 40.73]},
    {"type": "Point", "coordinates": [-73.99, 40.73, 1]},
    {"type": "Point", "coordinates": [-73.99, 40.73], "crs": {}},
    {"type": "LineString", "coordinates": [[-73.99, 40.73]]},
    {"type": "LineString", "coordinates": [POINT["coordinates"]] * (MAX_DRAWING_VERTICES + 1)},
    {"type": "LineString", "coordinates": [[-73.99000000000001, 40.73000000000001]] * MAX_DRAWING_VERTICES},
    {"type": "Polygon", "coordinates": []},
    {"type": "Polygon", "coordinates": [[[-73.99, 40.73], [-73.98, 40.74], [-73.97, 40.73], [-73.96, 40.73]]]},
])
def test_invalid_drawing_rejected_before_groq_or_db(drawing, query_client):
    with patch("app.services.groq_service.Groq") as groq, \
         patch("app.services.query_service.get_db_connection") as db:
        response = query_client.post(
            "/api/query",
            content=json.dumps({"geometry": drawing, "question": "Muestra calles que intersectan"}),
            headers={"Content-Type": "application/json"},
        )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][:2] == ["body", "geometry"]
    assert "input" not in response.json()["detail"][0]
    groq.assert_not_called()
    db.assert_not_called()


def test_drawing_and_clarification_are_mutually_exclusive(query_client):
    with patch("app.main.interpret_drawing_question") as interpret:
        response = query_client.post(
            "/api/query", json={"geometry": POINT, "clarificationId": "pending", "question": "50"}
        )
    assert response.status_code == 422
    interpret.assert_not_called()


@pytest.mark.parametrize("override", [
    {"layer": "unlisted_table"},
    {"operation": "buffer"},
    {"mode": "unsupported"},
    {"distance_m": 60000},
    {"sql": "SELECT 1"},
])
def test_disallowed_groq_intent_is_not_executed(override, query_client):
    intent = {"layer": "stations", "operation": "within_distance", "mode": "list", "distance_m": 100}
    intent.update(override)
    with patch("app.services.groq_service.Groq") as groq, \
         patch("app.services.groq_service.settings.GROQ_API_KEY", "test-only"), \
         patch("app.services.query_service.get_db_connection") as db:
        groq.return_value.chat.completions.create.return_value = groq_response(intent)
        response = query_client.post(
            "/api/query", json={"geometry": POINT, "question": "Muestra estaciones a 100 m del punto"}
        )
    assert response.json()["success"] is False
    db.assert_not_called()


@pytest.mark.parametrize("question", [
    "Muestra estaciones cerca del dibujo",
    "Muestra estaciones a menos de 50 metros del dibujo",
    "Muestra estaciones a 50 o 100 metros del dibujo",
    "Muestra estaciones a 50-100 m del dibujo",
    "Muestra estaciones a -100 metros del dibujo",
    "Muestra estaciones cerca de la ruta 100 metro",
])
def test_distance_must_be_unambiguous_and_match_intent(question):
    intent = DrawingIntent(layer="stations", operation="within_distance", mode="list", distance_m=100)
    with pytest.raises(ValueError, match="distancia explícita"):
        prepare_drawing_query(question, intent, json.dumps(POINT))


@pytest.mark.parametrize("distance", ["1 km", "mil metros", "0,5 km"])
def test_supported_metric_distances(distance):
    meters = 500 if distance == "0,5 km" else 1000
    intent = DrawingIntent(layer="streets", operation="within_distance", mode="count", distance_m=meters)
    sql, params = prepare_drawing_query(f"Cuenta calles a {distance} del dibujo", intent, json.dumps(LINE))
    assert "ST_DWithin" in sql
    assert params == (json.dumps(LINE), meters)


def test_postgis_invalid_geometry_stops_before_explain(query_client):
    cur, connection = mock_cursor(False)
    intent = DrawingIntent(layer="stations", operation="intersects", mode="list")
    with patch("app.main.interpret_drawing_question", return_value=intent), \
         patch("app.services.query_service.get_db_connection", return_value=connection):
        response = query_client.post(
            "/api/query", json={"geometry": POLYGON, "question": "Estaciones que intersectan el dibujo"}
        )
    assert response.status_code == 422
    assert "no es válido" in response.json()["detail"]
    assert cur.execute.call_count == 3
    assert "ST_IsValid" in cur.execute.call_args.args[0]
