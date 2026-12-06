from pathlib import Path
from contextlib import closing
import sqlite3
import pandas as pd
import streamlit as st
import altair as alt

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'serving.db'

# Reconstrucción de la base de datos en el servidor.
import gzip
import shutil

if not DB.exists():
    partes = sorted(ROOT.glob('serving.db.gz.part_*'))
    if partes:
        comprimido = ROOT / 'serving.db.gz'
        temporal = ROOT / 'serving.db.tmp'

        with comprimido.open('wb') as destino:
            for parte in partes:
                with parte.open('rb') as origen:
                    shutil.copyfileobj(origen, destino)

        with gzip.open(comprimido, 'rb') as origen:
            with temporal.open('wb') as destino:
                shutil.copyfileobj(origen, destino)

        temporal.replace(DB)
        comprimido.unlink()

st.set_page_config(page_title='Observatorio de incidencia | Jalisco', layout='wide')
if not DB.is_file():
    st.error('Falta serving.db junto a app.py.'); st.stop()

# Solo resultados agregados; no se cargan registros individuales.
JOIN = ''' FROM fact_incidencia_centro h JOIN dim_fecha f ON h.fecha_id=f.fecha_id
 JOIN dim_municipio m ON h.municipio_id=m.municipio_id
 JOIN dim_delito d ON h.delito_id=d.delito_id
 JOIN dim_colonia c ON h.colonia_id=c.colonia_id '''
@st.cache_data(show_spinner=False)
def query(sql, params, firma):
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro', uri=True)) as con:
        return pd.read_sql_query(sql, con, params=params)

firma = (DB.stat().st_mtime_ns, DB.stat().st_size)
def q(sql, params=()):
    return query(sql, tuple(params), firma)

st.title('Observatorio de incidencia delictiva')
st.caption('Región Centro de Jalisco | IIEG | Enero 2017 – agosto 2025')
st.markdown('**Pregunta de investigación:** ¿Cómo ha evolucionado la incidencia delictiva registrada en los municipios de la región Centro de Jalisco entre enero de 2017 y agosto de 2025, considerando el tipo de delito, la distribución territorial y los patrones temporales?')
st.sidebar.header('Filtros de análisis')
clauses, params = [], []
for field, table, column, label in [('f.anio','dim_fecha','anio','Año'),('m.zona_geografica','dim_municipio','zona_geografica','Zona'),('m.municipio','dim_municipio','municipio','Municipio'),('d.delito','dim_delito','delito','Delito')]:
    options=q(f'SELECT DISTINCT {column} FROM {table} ORDER BY {column}')[column].tolist()
    chosen=st.sidebar.multiselect(label, options, key=column, placeholder='Todos')
    if chosen:
        clauses.append(field+' IN ('+','.join('?' for _ in chosen)+')'); params.extend(chosen)
where=' WHERE '+' AND '.join(clauses) if clauses else ''
def agg(fields, extra='', extra_params=()):
    cols=', '.join(fields)
    w=where+(' AND ' if where else ' WHERE ')+extra if extra else where
    return q('SELECT '+cols+', SUM(h.cantidad) AS registros'+JOIN+w+' GROUP BY '+', '.join(str(i+1) for i in range(len(fields))), params+list(extra_params))

monthly=agg(['f.anio','f.mes','f.anio_mes']).sort_values('anio_mes')
if monthly.empty:
    st.warning('No hay registros para esta combinación de filtros.'); st.stop()
municipal=agg(['m.municipio']); crimes=agg(['d.delito']); zones=agg(['m.zona_geografica'])
total=int(monthly.registros.sum())
a,b,c,e=st.columns(4)
a.metric('Registros',f'{total:,}'); b.metric('Municipios',len(municipal)); c.metric('Tipos de delito',len(crimes)); e.metric('Meses con registros',len(monthly))
st.info('Conteos de registros, no tasas de riesgo. 2025 solo incluye enero–agosto. Los filtros vacíos incluyen todas las categorías.')
section=st.sidebar.radio('Sección', ['Evolución histórica','Territorio','Composición delictiva','Patrones temporales','Calidad y alcance'])

def bars(df, category, title, color='#256b91'):
    st.subheader(title)
    st.altair_chart(alt.Chart(df).mark_bar(color=color).encode(y=alt.Y(category+':N',sort='-x',title=None),x=alt.X('registros:Q',title='Registros'),tooltip=[category,'registros']).properties(height=max(180,min(520,len(df)*29))),use_container_width=True)

def heat(df,x,y,title):
    st.subheader(title)
    st.altair_chart(alt.Chart(df).mark_rect().encode(x=alt.X(x+':O',title=x),y=alt.Y(y+':N',title=y),color=alt.Color('registros:Q',scale=alt.Scale(scheme='blues')),tooltip=[x,y,'registros']).properties(height=420),use_container_width=True)

def line(df,x,title):
    st.subheader(title)
    st.altair_chart(alt.Chart(df).mark_line(point=True,color='#256b91').encode(x=alt.X(x+':T',title='Periodo'),y=alt.Y('registros:Q',title='Registros'),tooltip=[x,'registros']).properties(height=320),use_container_width=True)

if section=='Evolución histórica':
    # Completar meses observados sin registros bajo los filtros, no meses fuera de cobertura.
    years=st.session_state.get('anio',[]) or list(range(2017,2026))
    periods=pd.period_range('2017-01','2025-08',freq='M')
    calendar=pd.DataFrame({'anio_mes':[str(p) for p in periods if p.year in years]})
    monthly=calendar.merge(monthly[['anio_mes','registros']],how='left').fillna({'registros':0})
    monthly['periodo']=pd.to_datetime(monthly.anio_mes+'-01')
    monthly['anio']=monthly.periodo.dt.year; monthly['mes']=monthly.periodo.dt.month
    line(monthly,'periodo','1. Evolución mensual')
    annual=monthly.groupby('anio',as_index=False).registros.sum(); bars(annual,'anio','2. Totales anuales (2025 parcial)')
    comparable=monthly[monthly.mes<=8].groupby('anio',as_index=False).registros.sum()
    bars(comparable,'anio','3. Comparación homogénea: enero–agosto')
    comparable['variacion_pct']=comparable.registros.pct_change()*100
    comparable.loc[comparable.anio.diff()!=1,'variacion_pct']=float('nan')
    comparable.loc[~comparable.variacion_pct.abs().lt(float('inf')),'variacion_pct']=float('nan')
    st.dataframe(comparable)
    st.caption('Variación respecto al año inmediatamente anterior, cuando ambos están seleccionados y el denominador es positivo.')
    heat(monthly,'mes','anio','4. Calendario mensual por año')
    if len(comparable)>1:
        first,last=comparable.iloc[0],comparable.iloc[-1]
        st.write(f"Entre enero–agosto de {int(first.anio)} y {int(last.anio)}, los registros pasaron de {int(first.registros):,} a {int(last.registros):,} con los filtros actuales.")
elif section=='Territorio':
    bars(municipal,'municipio','5. Distribución municipal')
    bars(zones,'zona_geografica','6. Distribución por zona geográfica')
    heat(agg(['f.anio','m.municipio']),'anio','municipio','7. Evolución territorial por año')
    colonies=agg(['m.municipio','c.colonia'],'c.es_desconocida=0')
    if not colonies.empty:
        colonies['colonia_municipio']=colonies.colonia+' · '+colonies.municipio
        bars(colonies.nlargest(15,'registros'),'colonia_municipio','8. Colonias con más registros (15 principales)')
    else: st.info('No hay colonias identificadas en esta selección.')
    st.caption('Se excluyen colonias desconocidas únicamente de la gráfica 8. Los totales anuales incluyen 2025 parcial.')
    top=municipal.loc[municipal.registros.idxmax()]
    st.write(f"{top.municipio} concentra {top.registros/total:.1%} de los registros seleccionados; esto no implica mayor riesgo individual.")
elif section=='Composición delictiva':
    bars(crimes,'delito','9. Frecuencia por tipo de delito')
    bars(agg(['d.bien_afectado']),'bien_afectado','10. Bien jurídico afectado')
    heat(agg(['m.municipio','d.delito']),'municipio','delito','11. Delitos por municipio')
    composition=agg(['f.anio','d.delito'])
    composition['proporcion']=composition.registros/composition.groupby('anio').registros.transform('sum')
    st.subheader('12. Composición porcentual por año')
    st.altair_chart(alt.Chart(composition).mark_bar().encode(x=alt.X('anio:O',title='Año'),y=alt.Y('proporcion:Q',stack='zero',axis=alt.Axis(format='%'),title='Proporción'),color='delito:N',tooltip=['anio','delito','registros',alt.Tooltip('proporcion:Q',format='.1%')]).properties(height=380),use_container_width=True)
    top=crimes.loc[crimes.registros.idxmax()]; st.write(f"El delito más registrado en la selección es {top.delito} ({top.registros/total:.1%}).")
    st.caption('La composición de 2025 corresponde a un periodo parcial.')
elif section=='Patrones temporales':
    seasonal=agg(['f.mes','d.delito'])
    heat(seasonal,'mes','delito','13. Estacionalidad por delito (conteos acumulados)')
    days=agg(['f.dia_semana']); days['dia']=days.dia_semana.map(dict(enumerate(['Lunes','Martes','Miércoles','Jueves','Viernes','Sábado','Domingo'],1)))
    st.subheader('14. Registros por día de la semana')
    st.altair_chart(alt.Chart(days).mark_bar().encode(x=alt.X('dia:N',sort=['Lunes','Martes','Miércoles','Jueves','Viernes','Sábado','Domingo']),y='registros:Q',tooltip=['dia','registros']),use_container_width=True)
    hours=agg(["CAST(substr(h.hora,1,2) AS INTEGER) AS hora_num"],'h.hora IS NOT NULL AND h.hora_anomala=0')
    st.subheader('15. Distribución por hora del día')
    if not hours.empty:
        st.altair_chart(alt.Chart(hours).mark_bar().encode(x=alt.X('hora_num:O',title='Hora'),y='registros:Q',tooltip=['hora_num','registros']),use_container_width=True)
    st.caption(f'Cobertura horaria utilizable: {int(hours.registros.sum()):,} de {total:,}. Se excluyen horas nulas y anomalías marcadas de 2017.')
    st.caption('Los conteos por mes y día no se ajustan por número de días observados; 2025 tiene cobertura parcial.')
else:
    bars(agg(['h.hora_calidad']),'hora_calidad','16. Calidad de los horarios')
    quality=q('SELECT SUM(CASE WHEN h.hora IS NULL THEN h.cantidad ELSE 0 END) AS hora_faltante, SUM(CASE WHEN h.hora_anomala=1 THEN h.cantidad ELSE 0 END) AS hora_anomala, SUM(CASE WHEN c.es_desconocida=1 THEN h.cantidad ELSE 0 END) AS colonia_faltante, SUM(CASE WHEN h.x IS NULL OR h.y IS NULL THEN h.cantidad ELSE 0 END) AS coordenadas_faltantes'+JOIN+where,params)
    quality=quality.melt(var_name='indicador',value_name='registros'); bars(quality,'indicador','17. Limitaciones de cobertura')
    st.caption('Las categorías pueden superponerse; no deben sumarse. Las coordenadas no se muestran individualmente.')
    st.write('Se conservan registros idénticos porque no existe un identificador de evento en la fuente. Los datos no representan todos los delitos ni permiten estimar tasas sin población de referencia.')

with st.expander('Descargar resumen agregado de la selección'):
    export=agg(['f.anio','f.mes','m.municipio','m.zona_geografica','d.delito'])
    st.download_button('Descargar CSV',export.to_csv(index=False).encode('utf-8-sig'),'incidencia_filtrada.csv','text/csv')
st.caption('Fuente: IIEG Jalisco | Modelo dimensional SERVING | Consultas SQL de solo lectura.')
