// Pruebas de la pantalla de lotes de pollo (PRO-01 y PRO-03). Se corren con:  npm test
// HttpTestingController hace de servidor: cada prueba decide qué responde la API.
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { environment } from '../../../environments/environment';
import { LotesComponent } from './lotes.component';

const API = environment.api;
const LOTE = { id: 7, codigo: 'PE-01', proposito: 'engorde', fecha_ingreso: '2026-12-01', cantidad_inicial: 500, cantidad_actual: 497, estado: 'activo' };

describe('LotesComponent (PRO-01 y PRO-03)', () => {
  let servidor: HttpTestingController;
  let pantalla: ComponentFixture<LotesComponent>;

  beforeEach(async () => {
    TestBed.configureTestingModule({
      providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    servidor = TestBed.inject(HttpTestingController);
    pantalla = TestBed.createComponent(LotesComponent);
    servidor.expectOne((r) => r.url === `${API}/produccion/lotes-animal/`).flush({ results: [LOTE, { ...LOTE, id: 8, codigo: 'VIEJO', estado: 'cerrado' }] });
    servidor.expectOne((r) => r.url === `${API}/produccion/especies/`).flush({ results: [{ id: 1, nombre: 'Gallina' }] });
    servidor.expectOne((r) => r.url === `${API}/nucleo/zonas/`).flush({ results: [{ id: 3, nombre: 'Galpón 1' }] });
    servidor.expectOne((r) => r.url === `${API}/inventario/productos/`).flush({ results: [
      { id: 20, nombre: 'Concentrado iniciación', tipo: 'insumo' }, { id: 21, nombre: 'Huevo AA', tipo: 'producto_terminado' }] });
    await pantalla.whenStable();
    pantalla.detectChanges();
  });

  afterEach(() => servidor.verify());

  it('muestra solo los lotes activos y ofrece solo insumos como alimento', () => {
    const texto = pantalla.nativeElement.textContent as string;
    expect(texto).toContain('PE-01');
    expect(texto).not.toContain('VIEJO');
    expect(pantalla.componentInstance.insumos().map((p) => p.nombre)).toEqual(['Concentrado iniciación']);
  });

  it('PRO-01: registra el lote nuevo en línea y lo deja elegido', async () => {
    pantalla.componentInstance.nuevo.setValue({ codigo: 'PE-02', especie: '1', zona: '3', proposito: 'engorde', fecha_ingreso: '2026-12-20', cantidad_inicial: 300 });
    const hecho = pantalla.componentInstance.ingresar();
    const peticion = servidor.expectOne(`${API}/produccion/lotes-animal/`);
    expect(peticion.request.body).toEqual(jasmine.objectContaining({ codigo: 'PE-02', especie: 1, zona: 3, cantidad_inicial: 300 }));
    peticion.flush({ ...LOTE, id: 9, codigo: 'PE-02', cantidad_inicial: 300, cantidad_actual: 300 });
    await hecho;
    expect(pantalla.componentInstance.elegido()?.codigo).toBe('PE-02');
  });

  it('PRO-03: la mortalidad va a su ruta con el lote y el tipo, y descuenta las aves en pantalla', async () => {
    const c = pantalla.componentInstance;
    c.elegir(LOTE);
    c.mortalidad.setValue({ fecha: '2026-12-20', cantidad_afectada: 3, causa: 'calor' });
    const hecho = c.guardarMortalidad();
    const peticion = servidor.expectOne(`${API}/produccion/eventos-sanitario/`);
    expect(peticion.request.body).toEqual({ fecha: '2026-12-20', cantidad_afectada: 3, causa: 'calor', tipo: 'mortalidad', lote_animal: 7 });
    peticion.flush({ id: 1 });
    await hecho;
    expect(c.elegido()?.cantidad_actual).toBe(494);
  });

  it('PRO-03: sin señal avisa que el registro no se guardó', async () => {
    const c = pantalla.componentInstance;
    c.elegir(LOTE);
    c.alimento.setValue({ fecha: '2026-12-20', producto: '20', cantidad_kg: 25, origen: 'comprado' });
    const hecho = c.guardarAlimento();
    const peticion = servidor.expectOne(`${API}/produccion/registros-alimentacion/`);
    expect(peticion.request.body).toEqual(jasmine.objectContaining({ producto: 20, lote_animal: 7 }));
    peticion.error(new ProgressEvent('error'), { status: 0 });
    await hecho;
    expect(c.error()).toContain('no se guardó');
  });
});
