const { DataTypes } = require('sequelize');

module.exports = (sequelize) => {
  const Neighborhood = sequelize.define('Neighborhood', {
    gid: {
      type: DataTypes.INTEGER,
      primaryKey: true,
      autoIncrement: true
    },
    name: {
      type: DataTypes.STRING(100),
      allowNull: true
    },
    boroname: {
      type: DataTypes.STRING(50),
      allowNull: true
    },
    geom: {
      type: DataTypes.GEOMETRY('MULTIPOLYGON', 26918),
      allowNull: true
    }
  }, {
    tableName: 'nyc_neighborhoods',
    timestamps: false
  });

  return Neighborhood;
};
