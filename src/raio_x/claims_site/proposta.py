"""Afirmações propostas a partir de `DadosDoSite` (#283). Função pura: nada é gravado.

Só os campos de `CAMPOS_PROPOSTOS` saem daqui. Nada é inferido da aparência do site, e campo
não encontrado não vira proposta.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Final

from raio_x.empresas import Alvo, IdentidadeInvalida, alvo_valido
from raio_x.evidencias import Dimensao, EvidenciaInvalida, Natureza
from raio_x.site.extracao import Campo, DadosDoSite, e_tipo_de_pessoa

# Dimensão inicial de cada campo, a calibrar.
_DIMENSOES: Final = {
    "cnpj": Dimensao.RISCO,
    "razao_social": Dimensao.RISCO,
    "telefone": Dimensao.COMERCIAL,
    "email": Dimensao.COMERCIAL,
    "perfil_social": Dimensao.COMERCIAL,
    "endereco": Dimensao.RISCO,
    "descricao_institucional": Dimensao.COMERCIAL,
}
CAMPOS_PROPOSTOS: Final = tuple(_DIMENSOES)

# `Organization` e os subtipos dele no vocabulário do schema.org (baixado em 23/12/2026), sem
# `Physician` e os subtipos, que podem ser uma pessoa. Tipo fora da lista vira descarte.
_TIPOS_DE_ORGANIZACAO: Final = frozenset(
    """
    AccountingService AdultEntertainment Airline AmusementPark AnimalShelter ArchiveOrganization
    ArtGallery Attorney Audiology AutoBodyShop AutoDealer AutoPartsStore AutoRental AutoRepair
    AutoWash AutomatedTeller AutomotiveBusiness Bakery BankOrCreditUnion BarOrPub BeautySalon
    BedAndBreakfast BikeStore BookStore BowlingAlley Brewery CafeOrCoffeeShop Campground Casino
    ChildCare ClothingStore CollegeOrUniversity ComedyClub CommunityHealth ComputerStore
    Consortium ConvenienceStore Cooperative Corporation CovidTestingFacility DanceGroup DaySpa
    Dentist DepartmentStore Dermatology DiagnosticLab DietNutrition Distillery
    DryCleaningOrLaundry EducationalOrganization Electrician ElectronicsStore ElementarySchool
    Emergency EmergencyService EmploymentAgency EntertainmentBusiness ExerciseGym
    FastFoodRestaurant FinancialService FireStation Florist FoodEstablishment FundingAgency
    FundingScheme FurnitureStore GardenStore GasStation GeneralContractor Geriatric GolfCourse
    GovernmentOffice GovernmentOrganization GroceryStore Gynecologic HVACBusiness HairSalon
    HardwareStore HealthAndBeautyBusiness HealthClub HighSchool HobbyShop
    HomeAndConstructionBusiness HomeGoodsStore Hospital Hostel Hotel HousePainter IceCreamShop
    InsuranceAgency InternetCafe JewelryStore LegalService Library LibrarySystem LiquorStore
    LocalBusiness Locksmith LodgingBusiness MedicalBusiness MedicalClinic MedicalOrganization
    MensClothingStore MiddleSchool Midwifery MobilePhoneStore Motel MotorcycleDealer
    MotorcycleRepair MovieRentalStore MovieTheater MovingCompany MusicGroup MusicStore NGO
    NailSalon NewsMediaOrganization NightClub Notary Nursing Obstetric OfficeEquipmentStore
    Oncologic OnlineBusiness OnlineMarketplace OnlineStore Ophthalmology Optician Optometric
    Organization Otolaryngologic OutletStore PawnShop Pediatric PerformingGroup PetStore
    Pharmacy Physiotherapy PlasticSurgery Plumber Podiatric PoliceStation PoliticalParty
    PostOffice Preschool PrimaryCare ProfessionalService Project Psychiatric PublicHealth
    PublicSwimmingPool RadioStation RealEstateAgent RecyclingCenter ResearchOrganization
    ResearchProject Resort Restaurant RoofingContractor School SearchRescueOrganization
    SelfStorage ShoeStore ShoppingCenter SkiResort SportingGoodsStore SportsActivityLocation
    SportsClub SportsOrganization SportsTeam StadiumOrArena Store TattooParlor TelevisionStation
    TennisComplex TheaterGroup TireShop TouristInformationCenter ToyStore TravelAgency
    VacationRental VeterinaryCare WholesaleStore Winery WorkersUnion
    """.split()  # noqa: SIM905
)

# Propriedade declarada no JSON-LD -> campo do Claim.
_DECLARADOS: Final = {
    "legalName": "razao_social",
    "address": "endereco",
    "description": "descricao_institucional",
}


@dataclass(frozen=True, slots=True)
class Proposta:
    """Uma afirmação proposta. `valor`, `trecho` e `url` ficam fora do `repr`, para não ir a log."""

    alvo: Alvo
    campo: str
    valor: str = field(repr=False)
    trecho: str = field(repr=False)
    url: str = field(repr=False)
    dimensao: Dimensao
    natureza: Natureza = Natureza.FATO


def conferir_entrada(dados: object, alvo: object) -> None:
    """Recusa sem repetir o que foi recebido."""
    if not isinstance(dados, DadosDoSite):
        raise EvidenciaInvalida("Os dados precisam ser um DadosDoSite.")
    if not isinstance(alvo, Alvo):
        raise EvidenciaInvalida("O alvo é obrigatório.")
    try:
        alvo_valido(alvo)
    except IdentidadeInvalida:
        raise EvidenciaInvalida("Alvo fora do contrato.") from None


def _institucionais(dados: DadosDoSite) -> Iterator[tuple[str, Campo, bool]]:
    """(campo, achado, tipo aceito) do que o JSON-LD declara. Nó ou nome de pessoa fica fora."""
    pessoas = frozenset(dados.nomes_de_pessoa)
    for d in dados.declarados:
        if e_tipo_de_pessoa(d.tipos) or (
            d.propriedade == "legalName" and d.campo.valor.casefold() in pessoas
        ):
            continue
        aceito = not _TIPOS_DE_ORGANIZACAO.isdisjoint(d.tipos)
        yield _DECLARADOS[d.propriedade], d.campo, aceito


def de_tipo_desconhecido(dados: DadosDoSite) -> tuple[str, ...]:
    """O campo de cada valor que só nó de tipo fora da lista declara. Sem o valor."""
    aceitos: set[tuple[str, str]] = set()
    recusados: dict[tuple[str, str], str] = {}
    for campo, achado, aceito in _institucionais(dados):
        if aceito:
            aceitos.add((campo, achado.valor))
        else:
            recusados[campo, achado.valor] = campo
    return tuple(c for chave, c in recusados.items() if chave not in aceitos)


def _fontes(dados: DadosDoSite) -> Iterator[tuple[str, Campo]]:
    yield from (("cnpj", c) for c in dados.cnpjs)
    # Só o nome legal declarado; `name` é nome de exibição, não razão social.
    yield from ((campo, c) for campo, c, aceito in _institucionais(dados) if aceito)
    yield from (("telefone", c) for c in (*dados.telefones, *dados.whatsapps))
    yield from (("email", c) for c in dados.emails)
    yield from (("perfil_social", c) for c in dados.perfis_declarados)


def propor(dados: DadosDoSite, alvo: Alvo) -> tuple[Proposta, ...]:
    """Uma proposta por par (campo, valor), na ordem de `CAMPOS_PROPOSTOS`."""
    conferir_entrada(dados, alvo)
    propostas: dict[tuple[str, str], Proposta] = {}
    for campo, achado in _fontes(dados):
        propostas.setdefault(
            (campo, achado.valor),
            Proposta(
                alvo,
                campo,
                achado.valor,
                achado.origem.trecho,
                achado.origem.url,
                _DIMENSOES[campo],
            ),
        )
    return tuple(propostas.values())
